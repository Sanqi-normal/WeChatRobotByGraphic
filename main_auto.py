import time
from config_manager import ConfigManager
from window_manager import WindowManager
from message_detector import MessageDetector
from chat_session import ChatSession
from tool_client import ToolClient
from scheduler_service import SchedulerService
from vision_client import VisionClient
from functools import partial
import keyboard
from datetime import datetime
from dotenv import load_dotenv
class WeChatMultiRobot:
    def __init__(self):
        load_dotenv()
        print("=" * 50)
        print("微信多联系人/群聊智能机器人")
        print("=" * 50)
        
        # 初始化各模块
        self.config_manager = ConfigManager()
        self.window_manager = WindowManager()
        self.vision_client = VisionClient()
        self.message_detector = MessageDetector(vision_client=self.vision_client)
        self.tool_client = ToolClient()
        self.chat_session = ChatSession(tool_client=self.tool_client)
        self.scheduler_service = SchedulerService(
            self.config_manager,
            self.chat_session,
            self.window_manager
        )
        
        # 配置信息
        self.check_interval = self.config_manager.chat_config.get('check_interval', 2)
        self.mention_triggers = self.config_manager.chat_config.get('mention_triggers', [])
        self.should_exit = False
        
        # 窗口切换等待时间(秒)
        self.window_switch_delay = 0.3
        
        # 已初始化的窗口集合(避免重复打开)
        self.initialized_windows = set()
    
    def check_time_shutdown(self):
        """检查是否到达晚上11:30,如果是则设置退出标志"""
        now = datetime.now()
        if now.hour == 23 and now.minute == 30:
            print("\n[时间触发] 已到达晚上11:30,准备关闭机器人...")
            self.should_exit = True
            return True
        return False
    
    def initialize_sessions(self):
        """初始化所有会话"""
        print("\n初始化会话...")
        
        # 初始化联系人会话
        for contact in self.config_manager.chat_config.get('contacts', []):
            if isinstance(contact, dict):
                contact_name = contact['name']
            else:
                contact_name = contact
            
            system_prompt = self.config_manager.get_system_prompt(contact_name, 'contact')
            
            if self.window_manager.open_chat_window(contact_name):
                self.initialized_windows.add(contact_name)
                self.initialize_chat_session(contact_name, 'contact', system_prompt)
        
        # 初始化群聊会话
        for group in self.config_manager.chat_config.get('groups', []):
            if isinstance(group, dict):
                group_name = group['name']
                trigger_user = group.get('trigger_user')
            else:
                group_name = group
                trigger_user = None
            
            system_prompt = self.config_manager.get_system_prompt(group_name, 'group')
            
            if self.window_manager.open_chat_window(group_name):
                self.initialized_windows.add(group_name)
                self.initialize_chat_session(group_name, 'group', system_prompt, trigger_user)
        
        print("\n✓ 所有会话初始化完成\n")
    
    def initialize_chat_session(self, chat_name, chat_type, system_prompt, trigger_user=None):
        """初始化单个聊天会话"""
        print(f"\n{'='*50}")
        print(f"初始化会话: {chat_name} ({chat_type})")
        print(f"{'='*50}")
        
        # 创建会话
        session = self.chat_session.create_session(
            chat_name, chat_type, system_prompt, trigger_user
        )
        
        saved_history = session['history']
        saved_contents = {msg['content'] for msg in saved_history}
        
        # 截取并分析当前消息
        screenshot, offset = self.window_manager.capture_chat_area()
        blocks = self.message_detector.detect_message_blocks(screenshot, chat_type)
        
        print(f"检测到 {len(blocks)} 个消息块")
        print(f"已保存历史: {len(saved_history)} 条")
        
        current_history = []
        avatar_regions = []
        nickname_regions = []
        
        for i, block in enumerate(blocks):
            content_type, text = self.message_detector.extract_text_from_block(block, offset)
            
            if not text:
                continue
            
            if chat_type == 'contact':
                if text in saved_contents:
                    continue
                
                message = {
                    "role": block['role'],
                    "content": text
                }
                current_history.append(message)
                display_text = text[:50] + "..." if len(text) > 50 else text
                print(f"[{i+1}/{len(blocks)}] [{block['role']}] [{content_type}] {display_text}")
                
            elif chat_type == 'group':
                if block['role'] == 'user':
                    username, avatar_rect = self.message_detector.identify_group_speaker(
                        block, screenshot, chat_name
                    )
                    message_content = f"【{username}】'{text}"
                    
                    x, y, w, h = avatar_rect
                    avatar_regions.append((x, y, w, h))
                    nickname_x = x + w
                    nickname_w = int(self.message_detector.nickname_width * screenshot.width)
                    nickname_h = int(self.message_detector.nickname_height * screenshot.height)
                    nickname_regions.append((nickname_x, y, nickname_w, nickname_h))
                    
                    if message_content in saved_contents:
                        continue
                    
                    message = {
                        "role": "user",
                        "content": message_content
                    }
                    current_history.append(message)
                    display_text = text[:40] + "..." if len(text) > 40 else text
                    print(f"[{i+1}/{len(blocks)}] [{username}] [{content_type}] {display_text}")
                else:
                    if text in saved_contents:
                        continue
                    
                    message = {
                        "role": "assistant",
                        "content": text
                    }
                    current_history.append(message)
                    print(f"[{i+1}/{len(blocks)}] [AI] {text[:50]}...")
        
        # 保存调试图片
        self.message_detector.save_debug_image(
            screenshot, blocks, chat_name, chat_type,
            avatar_regions if chat_type == 'group' else None,
            nickname_regions if chat_type == 'group' else None
        )
        
        # 更新历史
        for msg in current_history:
            self.chat_session.add_message(chat_name, msg['role'], msg['content'])
        
        self.chat_session.save_chat_history(chat_name, session['history'])
        
        print(f"初始化完成,共 {len(session['history'])} 条消息\n")
    
    def switch_to_window(self, chat_name, max_retries=3):
        """
        切换到指定窗口(不执行打开流程,只激活已存在的窗口)
        返回: True表示成功切换,False表示失败
        """
        for attempt in range(max_retries):
            try:
                window = self.window_manager.get_chat_window(chat_name)
                if window:
                    time.sleep(self.window_switch_delay)
                    return True
                else:
                    print(f"未找到窗口 {chat_name},重试 {attempt + 1}/{max_retries}")
                    time.sleep(0.2)
            except Exception as e:
                print(f"切换窗口异常: {e},重试 {attempt + 1}/{max_retries}")
                time.sleep(0.2)
        
        return False
    
    def check_new_messages(self, chat_name):
        """
        检查新消息(串行化版本)
        确保在整个处理流程完成前不切换窗口
        """
        session = self.chat_session.sessions.get(chat_name)
        if not session:
            print(f"[警告] 会话 {chat_name} 不存在")
            return False
        
        # 1. 切换到目标窗口
        if not self.switch_to_window(chat_name):
            print(f"[错误] 无法切换到窗口: {chat_name}")
            return False
        
        # 2. 捕获并检测消息
        try:
            screenshot, offset = self.window_manager.capture_chat_area()
            blocks = self.message_detector.detect_message_blocks(screenshot, session['type'])
        except Exception as e:
            print(f"[错误] 捕获消息失败 ({chat_name}): {e}")
            return False
        
        if not blocks:
            return False
        
        # 3. 分析新消息
        saved_contents = {msg['content'] for msg in session['history'] if msg['role'] == 'user'}
        if session['type'] == 'group':
            saved_contents.update({msg['content'] for msg in session['pending_messages']})
        
        new_user_blocks = []
        avatar_regions = []
        nickname_regions = []
        has_mention = False  # 标记是否有@触发
        
        for block in reversed(blocks):
            if block['role'] != 'user':
                continue
            
            content_type, text = self.message_detector.extract_text_from_block(block, offset)
            
            if not text:
                text = "[内容提取失败]"
            
            if session['type'] == 'contact':
                message_content = text
                username = None
            else:
                username, avatar_rect = self.message_detector.identify_group_speaker(
                    block, screenshot, chat_name
                )
                message_content = f"【{username}】'{text}"
                
                x, y, w, h = avatar_rect
                avatar_regions.append((x, y, w, h))
                nickname_x = x + w
                nickname_w = int(self.message_detector.nickname_width * screenshot.width)
                nickname_h = int(self.message_detector.nickname_height * screenshot.height)
                nickname_regions.append((nickname_x, y, nickname_w, nickname_h))
                
                
                
            
            if message_content not in saved_contents:
                # 检查新消息是否包含@触发词
                if not has_mention and any(trigger in text for trigger in self.mention_triggers):
                    has_mention = True
                new_user_blocks.append({
                    'block': block,
                    'text': text,
                    'message_content': message_content,
                    'username': username,
                    'content_type': content_type
                })
            else:
                break
        
        if not new_user_blocks:
            return False
        
        new_user_blocks.reverse()
        avatar_regions.reverse()
        if nickname_regions:
            nickname_regions.reverse()
        
        # 4. 处理新消息
        print(f"\n{'='*50}")
        print(f"[{chat_name}] 检测到 {len(new_user_blocks)} 条新消息")
        
        for new_msg in new_user_blocks:
            text = new_msg['text']
            message_content = new_msg['message_content']
            content_type = new_msg['content_type']
            
            if session['type'] == 'contact':
                print(f"[用户] [{content_type}] {text}")
                self.chat_session.add_message(chat_name, "user", text)
            elif session['type'] == 'group':
                username = new_msg['username']
                print(f"[{username}] [{content_type}] {text}")
                self.chat_session.add_pending_message(chat_name, message_content)
        
        # 保存调试图片
        if session['type'] == 'contact':
            self.message_detector.save_debug_image(screenshot, blocks, chat_name, session['type'])
        else:
            self.message_detector.save_debug_image(
                screenshot, blocks, chat_name, session['type'],
                avatar_regions if avatar_regions else None,
                nickname_regions if nickname_regions else None
            )
        
        # 5. 决定是否回复
        should_reply = False
        
        if session['type'] == 'contact':
            # 联系人:只要不是纯文件/图片/视频失败,就回复
            last_msg = new_user_blocks[-1]
            last_type = last_msg['content_type']
            if last_type in ['text', 'image', 'video', 'link', 'app_link', 'emoji']:
                should_reply = True
        elif session['type'] == 'group':
            # 群聊:只要新消息中有任意一条包含@,就回复
            if has_mention:
                should_reply = True
                print(f"触发条件: 检测到@提及")
        
        # 6. 执行回复(完整流程,包括多轮工具调用)
        if should_reply:
            print(f"\n开始生成AI回复...")
            
            # 再次确认窗口仍然激活(在回复前)
            if not self.switch_to_window(chat_name):
                print(f"[错误] 回复前窗口验证失败: {chat_name}")
                self.chat_session.save_chat_history(chat_name, session['history'])
                print(f"{'='*50}\n")
                return False
            
            if session['type'] == 'group':
                self.chat_session.flush_pending_messages(chat_name)
            
            # 创建发送回调,绑定当前chat_name
            def send_with_window_check(chat_name_inner, content):
                """发送前确保窗口仍然激活"""
                if not self.switch_to_window(chat_name_inner):
                    print(f"[警告] 发送前窗口切换失败,跳过发送")
                    return False
                return self.window_manager.send_message(chat_name_inner, content)
            
            try:
                # 调用AI(包含所有工具调用循环)
                ai_response = self.chat_session.get_ai_response(
                    chat_name, 
                    send_callback=send_with_window_check
                )
                
                # 保存历史
                self.chat_session.save_chat_history(chat_name, session['history'])
                
                if ai_response:
                    print(f"\n✓ AI回复完成")
                else:
                    print(f"\n⚠ AI回复为空或仅包含工具调用")
                
            except Exception as e:
                print(f"[错误] AI回复过程出错: {e}")
                self.chat_session.save_chat_history(chat_name, session['history'])
            
            print(f"{'='*50}\n")
            return True
        else:
            if session['type'] == 'contact':
                print("内容类型不适合回复,已记录")
            else:
                print("未触发回复条件,消息已暂存")
            
            self.chat_session.save_chat_history(chat_name, session['history'])
            print(f"{'='*50}\n")
        
        return False
    
    def check_exit_key(self):
        """检查退出键是否按下"""
        if keyboard.is_pressed('tab'):
            print("\n检测到退出键按下...")
            self.should_exit = True
            return True
        return False
    
    def run(self):
        """运行机器人"""
        # ===== 新增: 等待微信登录 =====
        print("\n正在等待微信登录...")
        if not self.window_manager.wait_for_wechat_login():
            print("[错误] 微信登录失败或超时,程序退出")
            return
        print("✓ 微信已成功登录\n")
        
        print(f"\n监听联系人: {[c['name'] if isinstance(c, dict) else c for c in self.config_manager.chat_config.get('contacts', [])]}")
        print(f"监听群聊: {[g['name'] if isinstance(g, dict) else g for g in self.config_manager.chat_config.get('groups', [])]}")
        print(f"检查间隔: {self.check_interval}秒")
        print(f"@触发词: {self.mention_triggers}")
        print(f"工具数量: {len(self.tool_client.available_tools)}")
        print(f"定时任务: {len(self.config_manager.scheduler_config.get('tasks', []))} 个")
        print(f"图像识别: {'启用' if self.vision_client.enable_vision else '禁用'}")
        print(f"\n提示: 按Tab键可以随时退出程序\n")
        time.sleep(20)#等待微信进入
        # 初始化会话
        self.initialize_sessions()
        
        # ===== 新增:程序启动后,向所有群聊发送"已就绪"消息 =====
        print("\n正在发送上线公告(已就绪)...")
        for group in self.config_manager.chat_config.get('groups', []):
            if isinstance(group, dict):
                group_name = group['name']
            else:
                group_name = group
            
            if group_name in self.initialized_windows:  # 只对成功初始化的窗口发送
                if self.switch_to_window(group_name):
                    time.sleep(self.window_switch_delay)  # 确保窗口激活
                    self.window_manager.send_message(
                        group_name, 
                        "Alice已就绪"  # 可自行修改消息内容
                    )
                    print(f"  ✓ 已向群 [{group_name}] 发送上线消息")
                else:
                    print(f"  ✗ 无法切换到群 [{group_name}],跳过发送上线消息")
        print("上线公告发送完成\n")
        
        # 启动定时服务
        self.scheduler_service.start()
        
        try:
            chat_names = list(self.chat_session.sessions.keys())
            
            while not self.should_exit:
                # 检查是否到达关机时间
                if self.check_time_shutdown():
                    break
                
                # 串行化处理每个聊天窗口
                for chat_name in chat_names:
                    if self.check_exit_key():
                        break
                    
                    # 完整处理一个窗口(包括检测、回复、工具调用)
                    print(f"[巡检] {chat_name}")
                    self.check_new_messages(chat_name)
                    
                    # 处理完一个窗口后短暂休息
                    time.sleep(0.2)
                
                if self.should_exit:
                    break
                
                # 所有窗口检查完毕,等待下一轮
                print(f"\n等待 {self.check_interval} 秒后进行下一轮检查...")
                for _ in range(int(self.check_interval * 10)):
                    if self.check_exit_key():
                        break
                    time.sleep(0.1)
        
        except KeyboardInterrupt:
            print("\n检测到 Ctrl+C...")
        finally:
            print("\n正在停止...")
            print("\n正在发送下线公告(已休眠)...")
            for group in self.config_manager.chat_config.get('groups', []):
                if isinstance(group, dict):
                    group_name = group['name']
                else:
                    group_name = group
                
                if group_name in self.initialized_windows:
                    if self.switch_to_window(group_name):
                        time.sleep(self.window_switch_delay)
                        self.window_manager.send_message(
                            group_name, 
                            "Alice已休眠"  # 可自行修改消息内容
                        )
                        print(f"  ✓ 已向群 [{group_name}] 发送下线消息")
                    else:
                        print(f"  ✗ 无法切换到群 [{group_name}],跳过发送下线消息")
            print("下线公告发送完成\n")
            self.scheduler_service.stop()

            print("机器人已停止")

if __name__ == "__main__":
    robot = WeChatMultiRobot()
    robot.run()