import time
import pyautogui
import pygetwindow as gw
import pyperclip
from PIL import ImageGrab
import os
import subprocess
import win32gui
import win32con

class WindowManager:
    def __init__(self, screen_width=2560, screen_height=1600):
        self.screen_width = screen_width
        self.screen_height = screen_height
        
        # 捕获区域
        self.capture_area = {
            'left': 0.0,
            'top': 0.08,
            'right': 1.0,
            'bottom': 0.75
        }
        
        # 搜索栏第一个列表项位置
        self.first_list_item_pos = {
            'x': 0.1,
            'y': 0.1
        }
        
        # 微信程序路径(从环境变量读取)
        self.wechat_path = os.environ.get('WECHAT_PATH', r'C:\Program Files\Tencent\Weixin\Weixin.exe')
    
    def wait_for_wechat_login(self, timeout=180):
        """
        等待微信登录窗口并自动点击"进入微信"按钮
        timeout: 等待超时时间(秒),默认3分钟
        返回: True表示登录成功, False表示失败
        """
        print(f"等待微信登录窗口(超时: {timeout}秒)...")
        
        start_time = time.time()
        login_window_found = False
        
        # 阶段1: 等待登录窗口出现
        while time.time() - start_time < timeout:
            try:
                windows = gw.getWindowsWithTitle('微信')
                for window in windows:
                    # 登录窗口的标题通常也是"微信"
                    if window.title == '微信':
                        login_window_found = True
                        print(f"✓ 检测到微信登录窗口")
                        break
                
                if login_window_found:
                    break
                
                time.sleep(1)
                
            except Exception as e:
                print(f"检测窗口时出错: {e}")
                time.sleep(1)
        
        # 如果超时未找到登录窗口,尝试启动微信
        if not login_window_found:
            print(f"⚠ {timeout}秒内未检测到微信登录窗口,尝试启动微信程序...")
            
            if not os.path.exists(self.wechat_path):
                print(f"[错误] 微信程序不存在: {self.wechat_path}")
                print(f"请设置环境变量 WECHAT_PATH 为微信程序的完整路径")
                return False
            
            try:
                subprocess.Popen([self.wechat_path])
                print(f"✓ 已启动微信程序: {self.wechat_path}")
                time.sleep(3)  # 等待程序启动
                
                # 再次等待登录窗口
                retry_start = time.time()
                while time.time() - retry_start < 30:
                    windows = gw.getWindowsWithTitle('微信')
                    if windows:
                        login_window_found = True
                        print(f"✓ 检测到微信登录窗口")
                        break
                    time.sleep(1)
                
            except Exception as e:
                print(f"[错误] 启动微信失败: {e}")
                return False
        
        if not login_window_found:
            print("[错误] 无法找到或启动微信登录窗口")
            return False
        
        # 阶段2: 等待用户扫码登录,并点击"进入微信"按钮
        print("\n等待用户扫码登录...")
        print("正在寻找\"进入微信\"按钮...")
        
        # 尝试使用Windows API查找按钮
        click_success = False
        retry_count = 0
        max_retries = 60  # 最多尝试60秒
        
        while retry_count < max_retries and not click_success:
            try:
                # 方法1: 使用Windows API查找控件
                hwnd = win32gui.FindWindow(None, '微信')
                if hwnd:
                    # 查找名为"进入微信"的按钮控件
                    enter_button = self._find_button_by_text(hwnd, '进入微信')
                    
                    if enter_button:
                        print(f"✓ 通过Windows API找到\"进入微信\"按钮")
                        # 激活窗口
                        win32gui.SetForegroundWindow(hwnd)
                        time.sleep(0.5)
                        
                        # 点击按钮
                        win32gui.SendMessage(enter_button, win32con.BM_CLICK, 0, 0)
                        print(f"✓ 已点击\"进入微信\"按钮")
                        click_success = True
                        break
                
                # 如果API方法失败,尝试图像识别方法
                if not click_success and retry_count % 5 == 0:  # 每5秒尝试一次图像识别
                    print(f"尝试使用图像识别查找按钮... ({retry_count}/{max_retries})")
                    click_success = self._click_login_button_by_image()
                    if click_success:
                        break
                
                retry_count += 1
                time.sleep(1)
                
            except Exception as e:
                if retry_count % 10 == 0:  # 每10秒打印一次错误
                    print(f"查找按钮时出错: {e}")
                retry_count += 1
                time.sleep(1)
        
        if not click_success:
            print("[警告] 未能自动点击\"进入微信\"按钮,请手动点击")
            print("等待30秒以便手动操作...")
            time.sleep(30)
        
        # 阶段3: 等待主微信窗口出现
        print("\n等待微信主窗口...")
        main_window_found = False
        retry_start = time.time()
        
        while time.time() - retry_start < 30:
            main_window = self.get_main_wechat_window()
            if main_window:
                main_window_found = True
                print(f"✓ 微信主窗口已就绪")
                break
            time.sleep(1)
        
        return main_window_found
    
    def _find_button_by_text(self, parent_hwnd, button_text):
        """
        递归查找包含指定文本的按钮控件
        """
        button_hwnd = None
        
        def enum_child_windows(hwnd, _):
            nonlocal button_hwnd
            try:
                # 获取窗口类名和文本
                class_name = win32gui.GetClassName(hwnd)
                window_text = win32gui.GetWindowText(hwnd)
                
                # 检查是否是按钮控件且文本匹配
                if 'button' in class_name.lower() and button_text in window_text:
                    button_hwnd = hwnd
                    return False  # 停止枚举
                
            except Exception:
                pass
            
            return True  # 继续枚举
        
        try:
            win32gui.EnumChildWindows(parent_hwnd, enum_child_windows, None)
        except Exception:
            pass
        
        return button_hwnd
    
    def _click_login_button_by_image(self):
        """
        使用图像识别方法查找并点击"进入微信"按钮
        查找绿色方块(微信登录按钮的特征颜色)
        """
        try:
            # 先将微信窗口前置
            windows = gw.getWindowsWithTitle('微信')
            for window in windows:
                if window.title == '微信':
                    if not window.isActive:
                        window.activate()
            # 截取整个屏幕
            screenshot = ImageGrab.grab()
            width, height = screenshot.size
            
            # 定义绿色范围(微信按钮的绿色)
            # RGB范围: (7, 193, 96) 附近
            target_color = (7, 193, 96)
            tolerance = 30
            
            # 在屏幕中央区域搜索(登录按钮通常在窗口下方中央)
            search_left = int(width * 0.3)
            search_top = int(height * 0.4)
            search_right = int(width * 0.7)
            search_bottom = int(height * 0.8)
            
            # 搜索绿色区域
            for y in range(search_top, search_bottom, 10):
                for x in range(search_left, search_right, 10):
                    try:
                        pixel = screenshot.getpixel((x, y))
                        r, g, b = pixel[:3]
                        
                        # 检查是否匹配绿色
                        if (abs(r - target_color[0]) < tolerance and
                            abs(g - target_color[1]) < tolerance and
                            abs(b - target_color[2]) < tolerance):
                            
                            # 找到绿色区域,点击它
                            print(f"✓ 通过图像识别找到绿色按钮区域: ({x}, {y})")
                            pyautogui.click(x, y)
                            print(f"✓ 已点击登录按钮")
                            time.sleep(1)
                            return True
                            
                    except Exception:
                        continue
            
        except Exception as e:
            print(f"图像识别失败: {e}")
        
        return False
    
    def get_main_wechat_window(self):
        """获取主微信窗口"""
        try:
            windows = gw.getWindowsWithTitle('微信')
            for window in windows:
                if window.title == '微信':
                    if not window.isActive:
                        window.activate()
                    if not window.isMaximized:
                        window.maximize()
                    time.sleep(0.3)
                    return window
        except Exception as e:
            print(f"获取主微信窗口失败: {e}")
        return None
    
    def get_chat_window(self, chat_name):
        """获取指定聊天的独立窗口"""
        try:
            windows = gw.getWindowsWithTitle(chat_name)
            if windows:
                window = windows[0]
                if not window.isActive:
                    window.activate()
                if not window.isMaximized:
                    window.maximize()
                time.sleep(0.3)
                return window
        except Exception as e:
            print(f"获取窗口 {chat_name} 失败: {e}")
        return None
    
    def open_chat_window(self, chat_name):
        """打开并分离指定聊天窗口"""
        print(f"正在打开聊天窗口: {chat_name}")
        
        self.get_main_wechat_window()
        time.sleep(0.5)
        
        pyautogui.hotkey('ctrl', 'f')
        time.sleep(0.5)
        
        pyautogui.hotkey('ctrl', 'a')
        time.sleep(0.1)
        
        pyperclip.copy(chat_name)
        pyautogui.hotkey('ctrl', 'v')
        
        pyautogui.press('enter')
        time.sleep(0.5)
        
        screen_width, screen_height = pyautogui.size()
        click_x = int(screen_width * self.first_list_item_pos['x'])
        click_y = int(screen_height * self.first_list_item_pos['y'])
        pyautogui.doubleClick(click_x, click_y)
        time.sleep(1.0)
        
        window = self.get_chat_window(chat_name)
        if window:
            print(f"✓ 成功打开窗口: {chat_name}")
            return True
        else:
            print(f"✗ 未能打开窗口: {chat_name}")
            return False
    
    def capture_chat_area(self):
        """截取聊天区域"""
        screen_width, screen_height = pyautogui.size()
        
        x1 = int(screen_width * self.capture_area['left'])
        y1 = int(screen_height * self.capture_area['top'])
        x2 = int(screen_width * self.capture_area['right'])
        y2 = int(screen_height * self.capture_area['bottom'])
        
        screenshot = ImageGrab.grab(bbox=(x1, y1, x2, y2))
        return screenshot, (x1, y1, x2, y2)
    
    def send_message(self, chat_name, message):
        """发送微信消息"""
        try:
            self.get_chat_window(chat_name)
            time.sleep(0.3)
            
            screen_width, screen_height = pyautogui.size()
            click_x = int(screen_width * 0.5)
            click_y = int(screen_height * 0.9)
            pyautogui.click(click_x, click_y)
            time.sleep(0.2)
            
            pyperclip.copy(message)
            time.sleep(0.1)
            pyautogui.hotkey('ctrl', 'v')
            time.sleep(0.3)
            pyautogui.press('enter')
            time.sleep(0.2)
            
            print(f"✓ 已发送消息 ({len(message)}字)")
            return True
        except Exception as e:
            print(f"✗ 发送消息失败: {e}")
            return False