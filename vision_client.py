import os
import base64
import time
import hashlib
from pathlib import Path
from zai import ZhipuAiClient
from dotenv import load_dotenv
from io import BytesIO

class VisionClient:
    def __init__(self):
        load_dotenv()
        self.api_key = os.environ.get('GLM_API_KEY')
        self.model = "glm-4.6v-flash"
        self.enable_vision = os.environ.get('ENABLE_VISION', 'true').lower() == 'true'
        
        # 初始化智谱AI客户端
        if self.enable_vision and self.api_key:
            try:
                self.client = ZhipuAiClient(api_key=self.api_key)
                self.client_available = True
                print(f"✓ 智谱AI视觉客户端初始化成功，模型: {self.model}")
            except Exception as e:
                print(f"智谱AI客户端初始化失败: {e}")
                self.client_available = False
        else:
            self.client_available = False
            if not self.enable_vision:
                print("视觉功能已禁用")
            elif not self.api_key:
                print("未找到GLM_API_KEY环境变量")
        
        # 基于文件内容哈希的识别结果缓存（解决重复识别问题）
        self.recognition_cache = {}
        self.cache_max_size = 200      # 最大缓存条目
        self.cache_ttl = 3600 * 24      # 缓存有效期24小时

    def _get_file_hash(self, file_path):
        """流式计算文件的SHA256哈希，避免大文件占用过多内存"""
        hasher = hashlib.sha256()
        try:
            with open(file_path, 'rb') as f:
                for chunk in iter(lambda: f.read(8192), b''):
                    hasher.update(chunk)
            return hasher.hexdigest()
        except Exception as e:
            print(f"计算文件哈希失败 {file_path}: {e}")
            return None

    def _get_cache_key(self, file_hash, prompt):
        """生成缓存键：文件哈希 + prompt哈希"""
        if not file_hash:
            return None
        return f"{file_hash}:{hash(prompt)}"

    def _get_cached_result(self, cache_key):
        """获取缓存结果（若未过期）"""
        if not cache_key:
            return None
        if cache_key in self.recognition_cache:
            entry = self.recognition_cache[cache_key]
            if time.time() - entry['timestamp'] < self.cache_ttl:
                return entry['result']
            else:
                # 过期自动删除
                del self.recognition_cache[cache_key]
        return None

    def _set_cached_result(self, cache_key, result):
        """设置缓存结果并清理过多的旧缓存"""
        if not cache_key:
            return
        self.recognition_cache[cache_key] = {
            'result': result,
            'timestamp': time.time()
        }
        # 超出最大缓存数量时删除最旧的50条
        if len(self.recognition_cache) > self.cache_max_size:
            oldest_keys = sorted(
                self.recognition_cache.keys(),
                key=lambda k: self.recognition_cache[k]['timestamp']
            )[:50]
            for k in oldest_keys:
                del self.recognition_cache[k]

    def encode_file_to_base64(self, file_path):
        """将本地文件编码为base64 data URI"""
        try:
            with open(file_path, 'rb') as f:
                file_data = f.read()
            
            suffix = Path(file_path).suffix.lower()
            if suffix in ['.jpg', '.jpeg']:
                mime_type = 'image/jpeg'
            elif suffix == '.png':
                mime_type = 'image/png'
            elif suffix == '.gif':
                mime_type = 'image/gif'
            elif suffix == '.bmp':
                mime_type = 'image/bmp'
            elif suffix in ['.mp4', '.avi', '.mov', '.wmv']:
                mime_type = 'video/mp4'
            else:
                mime_type = 'application/octet-stream'
            
            base64_data = base64.b64encode(file_data).decode('utf-8')
            return f"data:{mime_type};base64,{base64_data}"
        except Exception as e:
            print(f"文件编码失败: {e}")
            return None

    def recognize_image(self, file_path, prompt="请详细描述这张图片的内容"):
        """识别图片内容（加入哈希缓存）"""
        if not self.enable_vision or not self.client_available:
            return "图片识别功能已禁用或不可用"
        
        file_hash = self._get_file_hash(file_path)
        cache_key = self._get_cache_key(file_hash, prompt)
        cached_result = self._get_cached_result(cache_key)
        if cached_result:
            print(f"✓ 从哈希缓存命中图片识别结果: {os.path.basename(file_path)}")
            return cached_result
        
        data_uri = self.encode_file_to_base64(file_path)
        if not data_uri:
            return "图片编码失败"
        
        try:
            print(f"正在识别图片（缓存未命中）: {os.path.basename(file_path)}")
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_uri}},
                            {"type": "text", "text": prompt}
                        ]
                    }
                ]
            )
            
            if response.choices and len(response.choices) > 0:
                result = response.choices[0].message.content
                self._set_cached_result(cache_key, result)
                return result
            else:
                error_msg = "图片识别失败: 无返回结果"
                return error_msg
                
        except Exception as e:
            print(f"图片识别API调用失败: {e}")
            return f"图片识别失败: {str(e)}"

    def recognize_video(self, file_path, prompt="请描述这个视频的主要内容"):
        """识别视频内容（逻辑与图片完全一致）"""
        if not self.enable_vision or not self.client_available:
            return "视频识别功能已禁用或不可用"
        
        file_hash = self._get_file_hash(file_path)
        cache_key = self._get_cache_key(file_hash, prompt)
        cached_result = self._get_cached_result(cache_key)
        if cached_result:
            print(f"✓ 从哈希缓存命中视频识别结果: {os.path.basename(file_path)}")
            return cached_result
        
        data_uri = self.encode_file_to_base64(file_path)
        if not data_uri:
            return "视频编码失败"
        
        try:
            print(f"正在识别视频（缓存未命中）: {os.path.basename(file_path)}")
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "video_url", "video_url": {"url": data_uri}},
                            {"type": "text", "text": prompt}
                        ]
                    }
                ]
            )
            
            if response.choices and len(response.choices) > 0:
                result = response.choices[0].message.content
                self._set_cached_result(cache_key, result)
                return result
            else:
                error_msg = "视频识别失败: 无返回结果"
                return error_msg
                
        except Exception as e:
            print(f"视频识别API调用失败: {e}")
            return f"视频识别失败: {str(e)}"

    def recognize_screenshot(self, screenshot, prompt="请描述图片中的内容"):
        """识别截图内容（截图无需缓存）"""
        if not self.enable_vision or not self.client_available:
            return "截图识别功能已禁用或不可用"
        
        try:
            buffered = BytesIO()
            screenshot.save(buffered, format="PNG")
            img_base64 = base64.b64encode(buffered.getvalue()).decode('utf-8')
            data_uri = f"data:image/png;base64,{img_base64}"
            
            print("正在识别截图...")
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_uri}},
                            {"type": "text", "text": prompt}
                        ]
                    }
                ]
            )
            
            if response.choices and len(response.choices) > 0:
                return response.choices[0].message.content
            else:
                return "截图识别失败: 无返回结果"
                
        except Exception as e:
            print(f"截图识别API调用失败: {e}")
            return f"截图识别失败: {str(e)}"

    def clear_cache(self, file_path=None):
        """清理缓存"""
        if file_path:
            file_hash = self._get_file_hash(file_path)
            if file_hash:
                keys_to_remove = [k for k in self.recognition_cache.keys() if k.startswith(file_hash)]
                for key in keys_to_remove:
                    del self.recognition_cache[key]
                print(f"已清理指定文件缓存: {file_path}")
        else:
            self.recognition_cache.clear()
            print("已清理所有视觉识别缓存")