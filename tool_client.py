import os
import json
import subprocess
import asyncio
from typing import Any, Dict, List, Optional

class ToolClient:
    def __init__(self, tools_manifest_path="mcp/tools-manifest.json", server_command=None):
        """
        初始化MCP工具客户端
        
        Args:
            tools_manifest_path: 工具清单文件路径（用于快速获取工具列表）
            server_command: MCP服务器启动命令，例如 ["node", "server.js"]
        """
        self.server_command = server_command
        self.server_process = None
        self.tools_manifest = self.load_tools_manifest(tools_manifest_path)
        self.available_tools = []
        self._request_id = 0
        
        # 如果提供了服务器命令，启动服务器并初始化
        if server_command:
            self._initialize_server()
    
    def _get_next_request_id(self) -> int:
        """获取下一个请求ID"""
        self._request_id += 1
        return self._request_id
    
    def _initialize_server(self):
        """启动MCP服务器并初始化连接"""
        try:
            # 启动MCP服务器进程（通过stdio通信）
            self.server_process = subprocess.Popen(
                self.server_command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1
            )
            
            # 发送初始化请求
            init_request = {
                "jsonrpc": "2.0",
                "id": self._get_next_request_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {
                        "roots": {"listChanged": False},
                        "sampling": {}
                    },
                    "clientInfo": {
                        "name": "python-mcp-client",
                        "version": "1.0.0"
                    }
                }
            }
            
            response = self._send_request(init_request)
            
            if response and "result" in response:
                # 发送 initialized 通知
                initialized_notification = {
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized"
                }
                self._send_notification(initialized_notification)
                
                # 获取工具列表
                self._fetch_tools()
                print("✓ MCP服务器初始化成功")
            else:
                print(f"✗ MCP服务器初始化失败: {response}")
                
        except Exception as e:
            print(f"✗ 启动MCP服务器失败: {e}")
    
    def _send_request(self, request: Dict) -> Optional[Dict]:
        """发送JSON-RPC请求并接收响应"""
        try:
            if not self.server_process or not self.server_process.stdin:
                return {"error": "服务器未运行"}
            
            # 发送请求
            request_str = json.dumps(request) + "\n"
            self.server_process.stdin.write(request_str)
            self.server_process.stdin.flush()
            
            # 读取响应
            response_str = self.server_process.stdout.readline()
            if response_str:
                return json.loads(response_str.strip())
            return None
            
        except Exception as e:
            print(f"发送请求失败: {e}")
            return {"error": str(e)}
    
    def _send_notification(self, notification: Dict):
        """发送JSON-RPC通知（不需要响应）"""
        try:
            if not self.server_process or not self.server_process.stdin:
                return
            
            notification_str = json.dumps(notification) + "\n"
            self.server_process.stdin.write(notification_str)
            self.server_process.stdin.flush()
            
        except Exception as e:
            print(f"发送通知失败: {e}")
    
    def _fetch_tools(self):
        """从MCP服务器获取工具列表"""
        try:
            request = {
                "jsonrpc": "2.0",
                "id": self._get_next_request_id(),
                "method": "tools/list"
            }
            
            response = self._send_request(request)
            
            if response and "result" in response:
                tools = response["result"].get("tools", [])
                self.available_tools = self._convert_mcp_tools_to_openai_format(tools)
                print(f"✓ 从MCP服务器获取到 {len(tools)} 个工具")
            else:
                print("✗ 获取工具列表失败")
                # 回退到使用本地manifest
                self.available_tools = self.parse_tools_manifest()
                
        except Exception as e:
            print(f"获取工具列表异常: {e}")
            # 回退到使用本地manifest
            self.available_tools = self.parse_tools_manifest()
    
    def _convert_mcp_tools_to_openai_format(self, mcp_tools: List[Dict]) -> List[Dict]:
        """将MCP格式的工具转换为OpenAI函数调用格式"""
        tools = []
        
        for tool in mcp_tools:
            tools.append({
                "type": "function",
                "function": {
                    "name": tool.get("name"),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("inputSchema", {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False
                    })
                }
            })
        
        return tools
    
    def load_tools_manifest(self, manifest_path):
        """加载工具清单（作为备用方案）"""
        try:
            if os.path.exists(manifest_path):
                with open(manifest_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            else:
                print(f"警告: 未找到工具清单文件 {manifest_path}")
                return {"tools": [], "schemas": {}}
        except Exception as e:
            print(f"加载工具清单失败: {e}")
            return {"tools": [], "schemas": {}}
    
    def parse_tools_manifest(self):
        """解析本地工具清单为OpenAI函数调用格式（备用方案）"""
        tools = []
        
        for tool in self.tools_manifest.get("tools", []):
            tool_name = tool.get("name")
            tool_description = tool.get("description", "")
            parameters = self.tools_manifest.get("schemas", {}).get(tool_name, {})
            
            if not parameters:
                print(f"警告: 工具 '{tool_name}' 未找到对应的schema定义，使用空参数模式")
                parameters = {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False
                }
            else:
                if "type" not in parameters:
                    parameters["type"] = "object"
            
            tools.append({
                "type": "function",
                "function": {
                    "name": tool_name,
                    "description": tool_description,
                    "parameters": parameters
                }
            })
        
        return tools
    
    def call_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict:
        """
        调用MCP工具
        
        Args:
            tool_name: 工具名称
            arguments: 工具参数（字典格式）
            
        Returns:
            工具执行结果
        """
        try:
            if not isinstance(arguments, dict):
                return {"error": "参数必须是字典格式"}
            
            print(f"调用工具: {tool_name}")
            print(f"参数: {json.dumps(arguments, indent=2, ensure_ascii=False)}")
            
            # 构造MCP工具调用请求
            request = {
                "jsonrpc": "2.0",
                "id": self._get_next_request_id(),
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": arguments
                }
            }
            
            response = self._send_request(request)
            
            if response and "result" in response:
                result = response["result"]
                print(f"✓ 工具调用成功: {tool_name}")
                
                # MCP返回的结果可能包含多个content块
                if isinstance(result, dict) and "content" in result:
                    content = result["content"]
                    if isinstance(content, list) and len(content) > 0:
                        # 提取第一个文本内容
                        first_content = content[0]
                        if first_content.get("type") == "text":
                            return {"result": first_content.get("text", "")}
                        else:
                            return {"result": first_content}
                    return {"result": content}
                
                return {"result": result}
                
            elif response and "error" in response:
                error = response["error"]
                error_msg = f"工具调用失败: {error.get('message', 'Unknown error')}"
                print(f"✗ {error_msg}")
                return {
                    "error": error_msg,
                    "error_code": error.get("code"),
                    "error_details": error.get("data")
                }
            else:
                error_msg = "工具调用失败: 无响应"
                print(f"✗ {error_msg}")
                return {"error": error_msg}
                
        except Exception as e:
            error_msg = f"工具调用异常: {str(e)}"
            print(f"✗ {error_msg}")
            return {"error": error_msg}
    
    def get_tools_for_ai(self) -> List[Dict]:
        """获取供AI使用的工具列表"""
        return self.available_tools
    
    def get_tool_names(self) -> List[str]:
        """获取所有可用工具的名称列表"""
        return [tool["function"]["name"] for tool in self.available_tools]
    
    def get_tool_info(self, tool_name: str) -> Optional[Dict]:
        """获取特定工具的详细信息"""
        for tool in self.available_tools:
            if tool["function"]["name"] == tool_name:
                return tool
        return None
    
    def validate_arguments(self, tool_name: str, arguments: Dict) -> tuple[bool, str]:
        """验证参数是否符合工具的schema定义"""
        tool_info = self.get_tool_info(tool_name)
        if not tool_info:
            return True, "工具未找到，跳过验证"
        
        tool_schema = tool_info["function"]["parameters"]
        required_params = tool_schema.get("required", [])
        
        # 检查必需参数
        missing_params = [param for param in required_params if param not in arguments]
        if missing_params:
            return False, f"缺少必需参数: {missing_params}"
        
        # 检查额外属性
        if tool_schema.get("additionalProperties", True) is False:
            allowed_params = list(tool_schema.get("properties", {}).keys())
            extra_params = [param for param in arguments.keys() if param not in allowed_params]
            if extra_params:
                return False, f"不允许的参数: {extra_params}"
        
        return True, "参数验证通过"
    
    def close(self):
        """关闭MCP服务器连接"""
        if self.server_process:
            try:
                # 发送关闭通知
                close_notification = {
                    "jsonrpc": "2.0",
                    "method": "notifications/cancelled"
                }
                self._send_notification(close_notification)
                
                # 终止进程
                self.server_process.terminate()
                self.server_process.wait(timeout=5)
                print("✓ MCP服务器已关闭")
            except Exception as e:
                print(f"关闭MCP服务器时出错: {e}")
                self.server_process.kill()
    
    def __del__(self):
        """析构函数，确保服务器进程被关闭"""
        self.close()


# 使用示例
if __name__ == "__main__":
    # 方式1: 连接到本地MCP服务器（需要提供服务器启动命令）
    client = ToolClient(
        tools_manifest_path="mcp/tools-manifest.json",
        server_command=["node", "path/to/your/mcp-server.js"]
    )
    
    # 方式2: 仅使用本地manifest（不连接服务器）
    # client = ToolClient(tools_manifest_path="mcp/tools-manifest.json")
    
    # 获取所有工具
    tools = client.get_tools_for_ai()
    print(f"\n可用工具数量: {len(tools)}")
    
    # # 获取工具名称列表
    tool_names = client.get_tool_names()
    print(f"可用工具: {tool_names}")
    