import os
import json
from dotenv import load_dotenv
from openai import OpenAI

class ChatSession:
    def __init__(self, data_dir="wechat_bot_data", tool_client=None):
        load_dotenv()
        self.data_dir = data_dir
        self.history_dir = os.path.join(data_dir, "chat_histories")
        os.makedirs(self.history_dir, exist_ok=True)
        
        self.client = OpenAI(
            api_key=os.environ.get('DEEPSEEK_API_KEY'),
            base_url="https://api.deepseek.com"
        )
        
        self.tool_client = tool_client
        self.sessions = {}
        self.max_history_length = 20  # 只保留最后几条消息
    
    def load_chat_history(self, chat_name):
        """加载聊天历史"""
        history_file = os.path.join(self.history_dir, f"{chat_name}.json")
        if os.path.exists(history_file):
            with open(history_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        return []
    
    def save_chat_history(self, chat_name, history):
        """保存聊天历史"""
        history_file = os.path.join(self.history_dir, f"{chat_name}.json")
        with open(history_file, 'w', encoding='utf-8') as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    
    def create_session(self, chat_name, chat_type, system_prompt, trigger_user=None):
        """创建会话"""
        saved_history = self.load_chat_history(chat_name)
        
        self.sessions[chat_name] = {
            'type': chat_type,
            'history': saved_history,
            'system_prompt': system_prompt,
            'trigger_user': trigger_user,
            'pending_messages': []
        }
        
        return self.sessions[chat_name]
    
    def add_message(self, chat_name, role, content):
        """添加消息到历史"""
        if chat_name not in self.sessions:
            return False
        
        message = {"role": role, "content": content}
        self.sessions[chat_name]['history'].append(message)
        
        return True
    
    def add_pending_message(self, chat_name, content):
        """添加待处理消息(群聊用)"""
        if chat_name not in self.sessions:
            return False
        
        message = {"role": "user", "content": content}
        self.sessions[chat_name]['pending_messages'].append(message)
        
        return True
    
    def flush_pending_messages(self, chat_name):
        """将待处理消息移入正式历史"""
        if chat_name not in self.sessions:
            return
        
        session = self.sessions[chat_name]
        session['history'].extend(session['pending_messages'])
        session['pending_messages'] = []
    
    def get_recent_history(self, chat_name):
            """
            获取最近的历史记录，智能处理工具调用链，防止上下文断裂
            """
            if chat_name not in self.sessions:
                return []
            
            history = self.sessions[chat_name]['history']
            total_count = len(history)
            
            # 1. 如果历史记录未超过最大限制，直接返回全部
            if total_count <= self.max_history_length:
                return history
            
            # 2. 设定初始截断点：保留最后的 max_history_length 条
            # 例如：总共50条，max=10，我们想从索引 40 开始截取
            start_index = total_count - self.max_history_length
            
            # 3. “边界修复” (Healing)：向前回溯，确保不切断工具链
            # 只要 start_index > 0，我们就检查当前位置是否尴尬，如果是，就还要往前多拿几条
            while start_index > 0:
                current_msg = history[start_index]

                # LLM 看到第一条消息是 tool 结果而没有前面的 assistant 调用，会报错或产生幻觉。
                if current_msg.get("role") == "tool":
                    start_index -= 1
                    continue

                if start_index > 0:
                    prev_msg = history[start_index - 1]
                    if current_msg.get("role") == "assistant" and prev_msg.get("role") == "tool":
                        start_index -= 1
                        continue
                break

            return history[start_index:]
    
    def get_ai_response(self, chat_name, custom_prompt=None, send_callback=None):
        """获取AI回复,支持多轮工具调用，并在有content时立即发送"""
        if chat_name not in self.sessions:
            return None
        
        session = self.sessions[chat_name]
        
        try:
            # 初始消息列表（只使用最近10条历史）
            recent_history = self.get_recent_history(chat_name)
            
            messages = [
                {"role": "system", "content": custom_prompt or session['system_prompt']},
                *recent_history
            ]
            
            # 准备API调用参数
            api_params = {
                "model": "deepseek-chat",
                "messages": messages,
                "stream": False
            }
            
            # 如果有工具可用,添加工具参数
            if self.tool_client and self.tool_client.available_tools:
                api_params["tools"] = self.tool_client.get_tools_for_ai()
                api_params["tool_choice"] = "auto"
            
            # 开始多轮循环
            while True:
                response = self.client.chat.completions.create(**api_params)
                
                assistant_message = response.choices[0].message
                
                # 如果有content，立即发送（如果有send_callback）并添加到history
                content = assistant_message.content
                if content and send_callback:
                    print(f"[AI Intermediate] {content}")
                    send_callback(chat_name, content)  # 发送到微信
                # 总是添加到history，即使没有send_callback
                history_entry = {
                    "role": "assistant",
                    "content": content or ""
                }
                
                # 如果有tool_calls，添加到history_entry
                if assistant_message.tool_calls:
                    history_entry["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": tc.type,
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments
                            }
                        } for tc in assistant_message.tool_calls
                    ]
                
                session['history'].append(history_entry)
                
                # 如果没有tool_calls，循环结束
                if not assistant_message.tool_calls:
                    self.save_chat_history(chat_name, session['history'])
                    return content  # 返回最终content（如果有）
                
                # 处理工具调用
                print(f"\n检测到 {len(assistant_message.tool_calls)} 个工具调用")
                
                for tool_call in assistant_message.tool_calls:
                    tool_name = tool_call.function.name
                    tool_args = json.loads(tool_call.function.arguments)
                    
                    tool_result = self.tool_client.call_tool(tool_name, tool_args)
                    
                    # 添加工具结果到history
                    session['history'].append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": json.dumps(tool_result, ensure_ascii=False)
                    })
                
                # 更新messages为最新history，准备下一轮
                recent_history = self.get_recent_history(chat_name)
                messages = [
                    {"role": "system", "content": custom_prompt or session['system_prompt']},
                    *recent_history
                ]
                api_params["messages"] = messages  # 更新api_params
                
        except Exception as e:
            print(f"AI请求失败: {e}")
            return None