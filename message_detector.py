import os
import time
import cv2
import numpy as np
import pyautogui
import pyperclip
import requests
import base64
import pygetwindow as gw
from PIL import Image, ImageDraw, ImageFont, ImageGrab
from io import BytesIO
from tkinter import Tk
from dotenv import load_dotenv

class MessageDetector:
    def __init__(self, screen_width=2560, screen_height=1600, data_dir="wechat_bot_data", vision_client=None):
        load_dotenv()
        self.screen_width = screen_width
        self.screen_height = screen_height
        self.data_dir = data_dir
        self.vision_client = vision_client
        # 记录已识别的文件路径，避免重复识别
        self.recognized_media_files = set()
        
        # 文件识别缓存
        self.file_recognition_cache = {}
        # 目录设置
        self.avatar_dir = os.path.join(data_dir, "avatar_mappings")
        self.debug_dir = os.path.join(data_dir, "debug_images")
        os.makedirs(self.avatar_dir, exist_ok=True)
        os.makedirs(self.debug_dir, exist_ok=True)
        
        # OCR配置
        self.ocr_api_key = os.environ.get("OCR_API_KEY",'key')
        self.ocr_api_url = "https://api.ocr.space/parse/image"
        
        # 头像和昵称相关尺寸
        self.avatar_width = 50 / screen_width
        self.avatar_height = 50 / screen_height
        self.avatar_to_bubble = 20 / screen_width
        self.avatar_to_bubble_top = 30 / screen_height
        self.nickname_width = 150 / screen_width
        self.nickname_height = 30 / screen_height
        
        # 聊天背景色
        self.chat_bg_color = np.array([237, 237, 237])
        
        # 头像区域边界
        self.left_avatar_right = 83
        self.right_avatar_left_ratio = 0.95
        
        # 消息类型识别等待时间
        self.window_wait_time = 0.5
        self.copy_wait_time = 0.3
    
    def detect_message_blocks(self, image, chat_type='contact'):
        """
        基于背景减除法检测消息块，支持文本、图片、视频、表情包等。
        通过计算像素与背景色的差异来识别所有非背景内容。
        """
        img_array = np.array(image)
        img_cv = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
        
        # 1. 定义消息区域 (ROI) - 排除左右两侧头像所在的垂直条带
        right_avatar_left = int(image.width * self.right_avatar_left_ratio)
        roi_mask = np.zeros(img_cv.shape[:2], dtype=np.uint8)
        # 只在左右头像之间的区域进行检测
        roi_mask[:, self.left_avatar_right:right_avatar_left] = 255
        
        # 2. 识别 AI 消息 (绿色气泡)
        # 使用你原本定义的绿色范围
        green_mask = cv2.inRange(img_cv,
                                 np.array([60, 180, 40]),
                                 np.array([200, 255, 150]))
        green_mask = cv2.bitwise_and(green_mask, roi_mask)
        
        # 3. 识别用户消息 (背景减除逻辑)
        # 微信标准背景色 BGR: [237, 237, 237]
        bg_color = np.array([237, 237, 237])
        
        # 计算当前图片与背景色的绝对差值
        diff = cv2.absdiff(img_cv, bg_color)
        
        # 将三通道差值转换为灰度（单通道），避免 threshold 报错
        diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
        
        # 二值化：只要差值大于 (阈值)，就认为是“内容”
        _, content_mask = cv2.threshold(diff_gray, 200, 255, cv2.THRESH_BINARY)
        
        # 4. 提取纯用户内容：从所有内容中减去 AI 的绿色部分
        user_raw_mask = cv2.subtract(content_mask, green_mask)
        user_final_mask = cv2.bitwise_and(user_raw_mask, roi_mask)
        
        # 5. 形态学处理：闭运算 (Closing)
        # 使用较大的卷积核将图片内部、文字行之间的空隙“糊”在一起，形成完整的块
        kernel = np.ones((15, 15), np.uint8)
        user_final_mask = cv2.morphologyEx(user_final_mask, cv2.MORPH_CLOSE, kernel)
        
        # AI 气泡也做同样的连通处理
        green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, kernel)
        
        # 6. 获取轮廓并分类
        raw_user_blocks = self._find_message_contours(user_final_mask, 'user')
        ai_blocks = self._find_message_contours(green_mask, 'assistant')
        
        # 7. 过滤干扰项 (时间戳通常居中，用户消息靠左)
        filtered_user_blocks = []
        center_x = image.width / 8
        
        for block in raw_user_blocks:
            # 过滤 A: 面积太小可能是噪点
            if block['area'] < 10:
                continue
            
            # 过滤 B: 位置过滤
            # 用户消息块的起点 x 坐标应该在左侧区域，不应超过屏幕左侧
            if block['x'] > center_x:
                continue
                
            filtered_user_blocks.append(block)
        
        # 合并并按垂直位置排序
        all_blocks = filtered_user_blocks + ai_blocks
        all_blocks.sort(key=lambda x: x['y'])
        
        return all_blocks
    
    def _find_message_contours(self, mask, role):
        """查找消息轮廓"""
        kernel = np.ones((10, 10), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        mask = cv2.dilate(mask, kernel, iterations=2)
        
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        blocks = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if area > 2000:
                x, y, w, h = cv2.boundingRect(contour)
                x = max(0, x - 5)
                y = max(0, y - 5)
                w = w + 10
                h = h + 10
                blocks.append({
                    'x': x, 'y': y, 'w': w, 'h': h,
                    'role': role,
                    'area': area
                })
        
        return blocks
    
    def extract_text_from_block(self, block, offset):
        """
        智能提取消息块内容，支持文字、图片、视频、文件、链接、表情包、语音等
        返回: (content_type, content_text)
        content_type: 'text', 'image', 'video', 'file', 'link', 'app_link', 'emoji', 'voice', 'unknown'
        """
        try:
            # 清空剪贴板
            pyperclip.copy('')
            time.sleep(0.05)
            
            # 计算点击位置
            screen_x = offset[0] + block['x'] + block['w'] // 2
            screen_y = offset[1] + block['y'] + block['h'] // 2
            
            # 双击消息
            pyautogui.doubleClick(screen_x, screen_y)
            time.sleep(self.window_wait_time)
            
            # 检查是否打开了新窗口
            new_window = self._detect_new_window()
            
            if new_window:
                return self._handle_new_window(new_window, block, offset)
            else:
                return self._handle_no_window(block, offset, screen_x, screen_y)
                
        except Exception as e:
            print(f"提取内容失败: {e}")
            return ('unknown', '[内容提取失败]')
    
    def _detect_new_window(self):
        """检测是否打开了新窗口"""
        try:
            all_windows = gw.getAllWindows()
            for window in all_windows:
                # 图片和视频窗口
                if window.title == "图片和视频":
                    return {'type': 'media', 'window': window}
                
                # 微信内部控件窗口（Qt窗口）
                if "Qt5" in str(type(window)) or "QWindow" in window.title:
                    return {'type': 'wechat_widget', 'window': window}
                
                # Chrome内嵌窗口（链接跳转）
                if window.title == "Chrome Legacy Window" or "Chrome_WidgetWin" in str(type(window)):
                    return {'type': 'chrome', 'window': window}
            
            return None
        except Exception as e:
            print(f"检测新窗口失败: {e}")
            return None
    
    def _handle_new_window(self, new_window, block, offset):
        """处理打开了新窗口的情况"""
        window_type = new_window['type']
        window = new_window['window']
        
        try:
            # 激活新窗口
            window.activate()
            time.sleep(0.2)
            
            if window_type == 'media':
                return self._handle_media_window(window, block, offset)
            elif window_type == 'wechat_widget':
                return self._handle_wechat_widget(window)
            elif window_type == 'chrome':
                return self._handle_chrome_window(block, offset)
            else:
                return self._handle_unknown_window(window)
                
        finally:
            # 关闭新窗口，返回微信
            try:
                window.close()
            except:
                pass
            time.sleep(0.2)
    
    def _handle_media_window(self, window, block, offset):
        """处理图片和视频窗口"""
        try:
            # 复制文件路径
            pyautogui.hotkey('ctrl', 'c')
            time.sleep(self.copy_wait_time)
            
            # 使用tkinter获取剪贴板内容
            tk = Tk()
            tk.withdraw()
            file_path = tk.clipboard_get()
            tk.destroy()
            
            if not file_path or not os.path.exists(file_path):
                print("无法获取媒体文件路径")
                return ('unknown', '[媒体文件]')
            
            # 判断是图片还是视频
            file_ext = os.path.splitext(file_path)[1].lower()
            
            if file_ext in ['.jpg', '.jpeg', '.png', '.gif', '.bmp']:
                content_type = 'image'
            elif file_ext in ['.mp4', '.avi', '.mov', '.wmv', '.flv']:
                content_type = 'video'
            else:
                return ('unknown', '[媒体文件]')
            
            # 检查是否已经识别过该文件（使用文件修改时间作为检查依据）
            file_mtime = os.path.getmtime(file_path)
            cache_key = f"{file_path}:{file_mtime}"
            
            if cache_key in self.file_recognition_cache:
                # 从缓存获取
                description = self.file_recognition_cache[cache_key]
                print(f"✓ 使用缓存的{content_type}识别结果")
            elif self.vision_client:
                # 进行识别
                if content_type == 'image':
                    print(f"正在识别图片: {file_path}")
                    description = self.vision_client.recognize_image(
                        file_path, 
                        "请详细描述这张图片的内容，包括主要物体、场景、文字等信息"
                    )
                else:
                    print(f"正在识别视频: {file_path}，请耐心等待...")
                    description = self.vision_client.recognize_video(
                        file_path,
                        "请描述这个视频的主要内容、场景和关键信息"
                    )
                
                # 缓存识别结果
                self.file_recognition_cache[cache_key] = description
            else:
                # 没有视觉客户端，返回基本类型
                description = f"[{content_type}]"
            
            return (content_type, description)
                
        except Exception as e:
            print(f"处理媒体窗口失败: {e}")
            return ('unknown', '[媒体文件]')
    
    def _handle_wechat_widget(self, window):
        """处理微信内部控件窗口"""
        try:
            window_title = window.title
            return ('link', f"[微信链接: {window_title}]")
        except:
            return ('link', '[微信链接]')
    
    def _handle_chrome_window(self, block, offset):
        """处理Chrome内嵌窗口（文本链接或应用链接）"""
        try:
            # 尝试右键复制
            screen_x = offset[0] + block['x'] + block['w'] // 2
            screen_y = offset[1] + block['y'] + block['h'] // 2
            
            pyautogui.rightClick(screen_x, screen_y)
            time.sleep(0.2)
            
            # 移动到复制选项（右下方）
            pyautogui.move(int(self.screen_width * 0.02), int(self.screen_height * 0.015))
            time.sleep(0.1)
            pyautogui.click()
            time.sleep(0.2)
            
            # 尝试获取剪贴板内容
            tk = Tk()
            tk.withdraw()
            try:
                link_text = tk.clipboard_get()
                tk.destroy()
                
                if link_text:
                    return ('link', f"[文本链接: {link_text}]")
            except:
                tk.destroy()
            
            # 如果复制失败，说明是应用链接
            return ('app_link', '[应用链接]')
                
        except Exception as e:
            print(f"处理Chrome窗口失败: {e}")
            return ('link', '[链接]')
    
    def _handle_unknown_window(self, window):
        """处理未知类型窗口（可能是特殊文件）"""
        try:
            window.close()
        except:
            pass
        return ('file', '[文件]')
    
    def _handle_no_window(self, block, offset, screen_x, screen_y):
        """处理没有打开新窗口的情况"""
        try:
            # 尝试复制
            pyautogui.hotkey('ctrl', 'c')
            time.sleep(self.copy_wait_time)
            
            # 获取剪贴板内容
            tk = Tk()
            tk.withdraw()
            try:
                clipboard_content = tk.clipboard_get()
                tk.destroy()
                
                if clipboard_content and clipboard_content.strip():
                    # 成功获取文本
                    pyperclip.copy('')  # 清空剪贴板
                    # 点击空白处取消选中
                    pyautogui.click(screen_x, offset[1] + offset[3] - 999)
                    time.sleep(0.05)
                    return ('text', clipboard_content.strip())
            except:
                tk.destroy()
            
            # 无法获取文本，可能是表情包或语音

            # 点击空白处取消选中
            pyautogui.click(screen_x, offset[1] + offset[3] - 999)
            time.sleep(0.05)
            
            return ('emoji', '[表情包/语音]')
                
        except Exception as e:
            print(f"处理无窗口情况失败: {e}")
            return ('unknown', '[内容]')
    
    def find_avatar_by_color_change(self, screenshot, block):
        """通过颜色变化精确定位头像"""
        img_array = np.array(screenshot)
        
        estimate_avatar_right = block['x'] - int(self.avatar_to_bubble * screenshot.width)
        estimate_avatar_left = estimate_avatar_right - int(self.avatar_width * screenshot.width)
        estimate_avatar_top = block['y'] - int(self.avatar_to_bubble_top * screenshot.height)
        estimate_avatar_bottom = estimate_avatar_top + int(self.avatar_height * screenshot.height)
        
        estimate_avatar_left = max(0, estimate_avatar_left)
        estimate_avatar_top = max(0, estimate_avatar_top)
        estimate_avatar_right = min(screenshot.width, estimate_avatar_right)
        estimate_avatar_bottom = min(screenshot.height, estimate_avatar_bottom)
        
        search_left = max(0, estimate_avatar_left - 20)
        search_top = max(0, estimate_avatar_top - 20)
        search_right = min(screenshot.width, estimate_avatar_right + 20)
        search_bottom = min(screenshot.height, estimate_avatar_bottom + 20)
        
        search_region = img_array[search_top:search_bottom, search_left:search_right]
        
        color_diff = np.abs(search_region.astype(np.float32) - self.chat_bg_color).sum(axis=2)
        
        threshold = 50
        avatar_mask = (color_diff > threshold).astype(np.uint8) * 255
        
        kernel = np.ones((5, 5), np.uint8)
        avatar_mask = cv2.morphologyEx(avatar_mask, cv2.MORPH_CLOSE, kernel)
        
        contours, _ = cv2.findContours(avatar_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            largest_contour = max(contours, key=cv2.contourArea)
            x, y, w, h = cv2.boundingRect(largest_contour)
            
            avatar_x = search_left + x
            avatar_y = search_top + y
            avatar_w = w
            avatar_h = h
            
            return (avatar_x, avatar_y, avatar_w, avatar_h)
        
        return (estimate_avatar_left, estimate_avatar_top, 
                estimate_avatar_right - estimate_avatar_left,
                estimate_avatar_bottom - estimate_avatar_top)
    
    def capture_avatar_and_nickname(self, screenshot, block):
        """截取头像和昵称区域"""
        avatar_x, avatar_y, avatar_w, avatar_h = self.find_avatar_by_color_change(screenshot, block)
        
        avatar_img = screenshot.crop((
            avatar_x,
            avatar_y,
            avatar_x+avatar_w,
            avatar_y + avatar_h
        ))
        
        nickname_x = avatar_x + avatar_w
        nickname_y = avatar_y
        nickname_w = int(self.nickname_width * screenshot.width)
        nickname_h = int(self.nickname_height * screenshot.height)
        
        nickname_img = screenshot.crop((
            nickname_x,
            nickname_y,
            nickname_x + nickname_w,
            nickname_y + nickname_h
        ))
        
        return avatar_img, nickname_img, (avatar_x, avatar_y, avatar_w, avatar_h)
    
    def match_avatar(self, avatar_img, group_name):
        """匹配头像"""
        group_avatar_dir = os.path.join(self.avatar_dir, group_name)
        if not os.path.exists(group_avatar_dir):
            os.makedirs(group_avatar_dir)
            return None
        
        avatar_array = np.array(avatar_img)
        avatar_resized = cv2.resize(avatar_array, (64, 64))
        
        best_match = None
        best_score = 0.6
        
        for avatar_file in os.listdir(group_avatar_dir):
            if not avatar_file.endswith('.png'):
                continue
            
            saved_path = os.path.join(group_avatar_dir, avatar_file)
            saved_avatar = Image.open(saved_path)
            saved_array = np.array(saved_avatar)
            saved_resized = cv2.resize(saved_array, (64, 64))
            
            similarity_score = self._calculate_comprehensive_similarity(avatar_resized, saved_resized)
            
            if similarity_score > best_score:
                best_score = similarity_score
                best_match = avatar_file.replace('.png', '')
        
        return best_match
    
    def _calculate_comprehensive_similarity(self, img1, img2):
        """计算综合相似度"""
        color_similarity = self._calculate_color_similarity(img1, img2)
        structural_similarity = self._calculate_ncc_similarity(img1, img2)
        hash_similarity = self._calculate_phash_similarity(img1, img2)
        
        combined_score = (color_similarity * 0.4 + 
                        structural_similarity * 0.4 + 
                        hash_similarity * 0.2)
        
        return combined_score
    
    def _calculate_color_similarity(self, img1, img2):
        """计算颜色直方图相似度"""
        hsv1 = cv2.cvtColor(img1, cv2.COLOR_RGB2HSV)
        hsv2 = cv2.cvtColor(img2, cv2.COLOR_RGB2HSV)
        
        hist1 = cv2.calcHist([hsv1], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
        hist2 = cv2.calcHist([hsv2], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
        
        cv2.normalize(hist1, hist1, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
        cv2.normalize(hist2, hist2, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
        
        similarity = cv2.compareHist(hist1, hist2, cv2.HISTCMP_BHATTACHARYYA)
        color_score = 1.0 - similarity
        
        return max(0, min(1, color_score))
    
    def _calculate_ncc_similarity(self, img1, img2):
        """使用归一化互相关计算结构相似度"""
        gray1 = cv2.cvtColor(img1, cv2.COLOR_RGB2GRAY)
        gray2 = cv2.cvtColor(img2, cv2.COLOR_RGB2GRAY)
        
        if gray1.shape != gray2.shape:
            gray2 = cv2.resize(gray2, (gray1.shape[1], gray1.shape[0]))
        
        gray1 = gray1.astype(np.float32)
        gray2 = gray2.astype(np.float32)
        
        gray1_norm = gray1 - np.mean(gray1)
        gray2_norm = gray2 - np.mean(gray2)
        
        numerator = np.sum(gray1_norm * gray2_norm)
        denominator = np.sqrt(np.sum(gray1_norm ** 2) * np.sum(gray2_norm ** 2))
        
        if denominator == 0:
            return 0.0
        
        ncc = numerator / denominator
        ncc_score = (ncc + 1) / 2
        
        return max(0, min(1, ncc_score))
    
    def _calculate_phash_similarity(self, img1, img2):
        """计算感知哈希相似度"""
        hash1 = self._calculate_perceptual_hash(img1)
        hash2 = self._calculate_perceptual_hash(img2)
        
        hamming_distance = self._hamming_distance(hash1, hash2)
        similarity = 1.0 - (hamming_distance / 64.0)
        
        return max(0, min(1, similarity))
    
    def _calculate_perceptual_hash(self, img):
        """计算感知哈希"""
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        small = cv2.resize(gray, (32, 32))
        
        dct_result = cv2.dct(small.astype(np.float32))
        dct_low_freq = dct_result[:8, :8]
        
        avg = np.mean(dct_low_freq[1:, 1:])
        hash_value = (dct_low_freq > avg).flatten()
        
        hash_int = 0
        for i, value in enumerate(hash_value):
            if value:
                hash_int |= 1 << i
        
        return hash_int
    
    def _hamming_distance(self, hash1, hash2):
        """计算汉明距离"""
        xor_result = hash1 ^ hash2
        distance = 0
        while xor_result:
            distance += 1
            xor_result &= xor_result - 1
        return distance
    
    def ocr_username(self, nickname_img):
        """使用OCR识别昵称"""
        try:
            buffered = BytesIO()
            nickname_img.save(buffered, format="PNG")
            img_base64 = base64.b64encode(buffered.getvalue()).decode()
            
            payload = {
                'apikey': self.ocr_api_key,
                'base64Image': f'data:image/png;base64,{img_base64}',
                'language': 'chs',
                'isOverlayRequired': False,
                'detectOrientation': True,
                'scale': True,
                'OCREngine': 2
            }
            
            response = requests.post(self.ocr_api_url, data=payload, timeout=10)
            result = response.json()
            
            if result.get('IsErroredOnProcessing'):
                return "未知用户"
            
            parsed_text = result.get('ParsedResults', [{}])[0].get('ParsedText', '')
            username = parsed_text.strip().replace('\n', '').replace('\r', '')
            
            if username:
                print(f"✓ OCR识别昵称: {username}")
                return username
            else:
                return "未知用户"
                
        except Exception as e:
            print(f"OCR识别失败: {e}")
            return "未知用户"
    
    def save_avatar(self, avatar_img, username, group_name):
        """保存头像到映射库"""
        group_avatar_dir = os.path.join(self.avatar_dir, group_name)
        os.makedirs(group_avatar_dir, exist_ok=True)
        
        avatar_path = os.path.join(group_avatar_dir, f"{username}.png")
        avatar_img.save(avatar_path)
        print(f"✓ 保存新头像: {username}")
    
    def identify_group_speaker(self, block, screenshot, group_name):
        """识别群聊发言人"""
        avatar_img, nickname_img, avatar_rect = self.capture_avatar_and_nickname(screenshot, block)
        
        username = self.match_avatar(avatar_img, group_name)
        
        if username is None:
            username = self.ocr_username(nickname_img)
            if username and username != "未知用户":
                self.save_avatar(avatar_img, username, group_name)
        
        return username, avatar_rect
    
    def save_debug_image(self, screenshot, blocks, chat_name, chat_type, avatar_regions=None, nickname_regions=None):
        """保存带可视化标注的调试图片"""
        debug_img = screenshot.copy()
        draw = ImageDraw.Draw(debug_img)
        
        try:
            font = ImageFont.truetype("simhei.ttf", 20)
        except:
            font = ImageFont.load_default()
        
        for block in blocks:
            color = (255, 0, 0) if block['role'] == 'user' else (0, 255, 0)
            draw.rectangle(
                [block['x'], block['y'], block['x'] + block['w'], block['y'] + block['h']],
                outline=color,
                width=3
            )
            label = "用户" if block['role'] == 'user' else "AI"
            draw.text((block['x'], block['y'] - 25), label, fill=color, font=font)
        
        if avatar_regions:
            for i, avatar_region in enumerate(avatar_regions):
                x, y, w, h = avatar_region
                draw.rectangle([x, y, x + w, y + h], outline=(0, 0, 255), width=3)
        
        if nickname_regions:
            for i, nickname_region in enumerate(nickname_regions):
                x, y, w, h = nickname_region
                draw.rectangle([x, y, x + w, y + h], outline=(255, 165, 0), width=2)
        
        right_avatar_left = int(screenshot.width * self.right_avatar_left_ratio)
        draw.line([(self.left_avatar_right, 0), (self.left_avatar_right, screenshot.height)], 
                  fill=(255, 255, 0), width=2)
        draw.line([(right_avatar_left, 0), (right_avatar_left, screenshot.height)], 
                  fill=(255, 255, 0), width=2)
        
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        debug_path = os.path.join(self.debug_dir, f"{chat_name}_{chat_type}_{timestamp}.png")
        debug_img.save(debug_path)
        print(f"✓ 保存调试图片: {debug_path}")