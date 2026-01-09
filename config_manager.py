import os
import json

class ConfigManager:
    def __init__(self, data_dir="wechat_bot_data"):
        self.data_dir = data_dir
        self.config_file = os.path.join(data_dir, "chat_config.json")
        self.scheduler_file = os.path.join(data_dir, "scheduler_config.json")
        
        os.makedirs(data_dir, exist_ok=True)
        
        self.chat_config = self.load_chat_config()
        self.scheduler_config = self.load_scheduler_config()
    
    def load_chat_config(self):
        """加载聊天配置"""
        if os.path.exists(self.config_file):
            with open(self.config_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        else:
            default_config = {
                "contacts": [
                    {
                        "name": "Bob",
                        "system_prompt": None
                    }
                ],
                "groups": [
                    {
                        "name": "群聊1",
                        "trigger_user": "user",
                        "system_prompt": None
                    }
                ],
                "check_interval": 2,
                "mention_triggers": ["@Alice"],
                "default_contact_prompt": "你是Alice，通过微信与用户对话，保持礼貌",
                "default_group_prompt": "你是Alice，在微信群聊中与多个群友对话，保持礼貌"
            }
            self.save_chat_config(default_config)
            return default_config
    
    def load_scheduler_config(self):
        """加载定时任务配置"""
        if os.path.exists(self.scheduler_file):
            with open(self.scheduler_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        else:
            default_scheduler = {
                "tasks": [
                    {
                        "name": "早安问候",
                        "enabled": True,
                        "time": "08:00",
                        "target_type": "group",
                        "target_name": "群聊1",
                        "prompt": "请生成一条简短的早安问候，包含今天的日期和天气预报(使用工具查询天气)"
                    },
                    {
                        "name": "晚安消息",
                        "enabled": True,
                        "time": "22:00",
                        "target_type": "group",
                        "target_name": "群聊1",
                        "prompt": "请生成一条温馨的晚安消息"
                    }
                ]
            }
            self.save_scheduler_config(default_scheduler)
            return default_scheduler
    
    def save_chat_config(self, config=None):
        """保存聊天配置"""
        if config is None:
            config = self.chat_config
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    
    def save_scheduler_config(self, config=None):
        """保存定时任务配置"""
        if config is None:
            config = self.scheduler_config
        with open(self.scheduler_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    
    def get_system_prompt(self, chat_name, chat_type):
        """获取系统提示词"""
        if chat_type == 'contact':
            for contact in self.chat_config['contacts']:
                if isinstance(contact, dict) and contact['name'] == chat_name:
                    return contact.get('system_prompt') or self.chat_config.get('default_contact_prompt')
                elif isinstance(contact, str) and contact == chat_name:
                    return self.chat_config.get('default_contact_prompt')
        elif chat_type == 'group':
            for group in self.chat_config['groups']:
                if isinstance(group, dict) and group['name'] == chat_name:
                    prompt = group.get('system_prompt')
                    if prompt:
                        return prompt
                    else:
                        return self.chat_config.get('default_group_prompt', '').replace('群聊', f'群聊"{chat_name}"')
        
        return self.chat_config.get(f'default_{chat_type}_prompt', '')