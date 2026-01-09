import schedule
import time
import threading
from datetime import datetime

class SchedulerService:
    def __init__(self, config_manager, chat_session, window_manager):
        self.config_manager = config_manager
        self.chat_session = chat_session
        self.window_manager = window_manager
        self.running = False
        self.thread = None
    
    def setup_tasks(self):
        """设置定时任务"""
        schedule.clear()
        
        tasks = self.config_manager.scheduler_config.get('tasks', [])
        
        for task in tasks:
            if not task.get('enabled', True):
                continue
            
            task_time = task.get('time', '08:00')
            task_name = task.get('name', 'Unnamed Task')
            
            print(f"注册定时任务: {task_name} @ {task_time}")
            
            schedule.every().day.at(task_time).do(
                self.execute_task,
                task=task
            )
    
    def execute_task(self, task):
        """执行定时任务"""
        try:
            task_name = task.get('name', 'Unnamed')
            target_type = task.get('target_type', 'group')
            target_name = task.get('target_name')
            prompt = task.get('prompt', '')
            
            print(f"\n{'='*50}")
            print(f"执行定时任务: {task_name}")
            print(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"目标: {target_name} ({target_type})")
            print(f"{'='*50}")
            
            if not target_name:
                print("✗ 任务配置错误: 未指定目标")
                return
            
            # 检查会话是否存在
            if target_name not in self.chat_session.sessions:
                print(f"✗ 会话 {target_name} 不存在")
                return
            
            # 获取AI响应
            print(f"正在请求AI生成内容...")
            ai_response = self.chat_session.get_ai_response(target_name, custom_prompt=prompt)
            
            if not ai_response:
                print("✗ AI响应失败")
                return
            
            print(f"AI生成内容: {ai_response}")
            
            # 发送消息
            success = self.window_manager.send_message(target_name, ai_response)
            
            if success:
                # 保存到历史(定时任务的消息不算用户消息,只保存AI回复)
                self.chat_session.save_chat_history(
                    target_name,
                    self.chat_session.sessions[target_name]['history']
                )
                print(f"✓ 定时任务执行成功: {task_name}")
            else:
                print(f"✗ 定时任务发送失败: {task_name}")
            
            print(f"{'='*50}\n")
            
        except Exception as e:
            print(f"✗ 定时任务执行异常: {e}")
    
    def start(self):
        """启动定时服务"""
        if self.running:
            print("定时服务已在运行")
            return
        
        self.setup_tasks()
        self.running = True
        
        def run_schedule():
            while self.running:
                schedule.run_pending()
                time.sleep(1)
        
        self.thread = threading.Thread(target=run_schedule, daemon=True)
        self.thread.start()
        
        print("✓ 定时服务已启动")
    
    def stop(self):
        """停止定时服务"""
        self.running = False
        if self.thread:
            self.thread.join(timeout=2)
        schedule.clear()
        print("✓ 定时服务已停止")