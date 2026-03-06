"""
扫码签到系统 - Flask应用
支持二维码生成、位置记录和签到管理
"""

from flask import Flask, render_template, request, jsonify, redirect, url_for
from datetime import datetime
import qrcode
import os
import json
import uuid
import logging
import socket
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'

# 配置常量
DATA_FILE = 'attendance_data.json'
STATIC_DIR = 'static'
QRCODE_DIR = os.path.join(STATIC_DIR, 'qrcodes')
HOST = '0.0.0.0'
PORT = 5000

# 初始化目录和文件
def get_local_ip():
    """
    获取本机的局域网IP地址
    Returns:
        str: 本机IP地址
    """
    try:
        # 创建一个UDP socket连接到公共DNS服务器
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        return local_ip
    except Exception as e:
        logger.warning(f"获取本机IP失败，使用默认地址: {e}")
        return "127.0.0.1"

def get_server_url():
    """
    获取服务器URL（用于生成二维码）
    优先使用环境变量中的公网地址，否则使用本地IP
    Returns:
        str: 服务器URL
    """
    # 检查是否设置了公网地址（如ngrok地址）
    public_url = os.environ.get('PUBLIC_URL', '')
    if public_url:
        return public_url.rstrip('/')
    
    # 否则使用本地IP
    local_ip = get_local_ip()
    return f"http://{local_ip}:{PORT}"

def init_app():
    """初始化应用所需的目录和文件"""
    try:
        # 创建必要的目录
        os.makedirs(QRCODE_DIR, exist_ok=True)
        os.makedirs('templates', exist_ok=True)
        
        # 初始化数据文件
        if not os.path.exists(DATA_FILE):
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump([], f)
        
        logger.info("应用初始化完成")
    except Exception as e:
        logger.error(f"应用初始化失败: {e}")

# 初始化地理编码器
try:
    geolocator = Nominatim(user_agent="attendance_app_v1.0")
    logger.info("地理编码器初始化成功")
except Exception as e:
    logger.error(f"地理编码器初始化失败: {e}")
    geolocator = None

def load_attendance_data():
    """
    加载签到数据
    Returns:
        list: 签到记录列表
    """
    try:
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            # 确保返回的是列表
            if isinstance(data, list):
                return data
            return []
    except FileNotFoundError:
        logger.warning(f"数据文件不存在: {DATA_FILE}")
        return []
    except json.JSONDecodeError as e:
        logger.error(f"数据文件格式错误: {e}")
        return []
    except Exception as e:
        logger.error(f"加载数据失败: {e}")
        return []

def save_attendance_data(data):
    """
    保存签到数据
    Args:
        data: 要保存的数据列表
    """
    try:
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        logger.info(f"成功保存 {len(data)} 条签到记录")
    except Exception as e:
        logger.error(f"保存数据失败: {e}")

def get_location_name(lat, lon):
    """
    根据经纬度获取地点名称
    Args:
        lat: 纬度
        lon: 经度
    Returns:
        str: 地点名称或默认值
    """
    if geolocator is None:
        return "地理编码服务不可用"
    
    if not lat or not lon or lat == 0 or lon == 0:
        return "位置信息无效"
    
    try:
        location = geolocator.reverse(f"{lat}, {lon}", language='zh-CN', timeout=5)
        if location and location.address:
            return location.address
        return f"经度: {lon:.4f}, 纬度: {lat:.4f}"
    except GeocoderTimedOut:
        logger.warning("地理编码请求超时")
        return f"经度: {lon:.4f}, 纬度: {lat:.4f}"
    except GeocoderServiceError as e:
        logger.error(f"地理编码服务错误: {e}")
        return f"经度: {lon:.4f}, 纬度: {lat:.4f}"
    except Exception as e:
        logger.error(f"获取地点名称失败: {e}")
        return f"经度: {lon:.4f}, 纬度: {lat:.4f}"

def validate_checkin_data(data):
    """
    验证签到数据
    Args:
        data: 签到数据字典
    Returns:
        tuple: (是否有效, 错误信息)
    """
    if not data:
        return False, "数据为空"
    
    name = data.get('name', '').strip()
    if not name:
        return False, "请输入姓名"
    
    if len(name) > 50:
        return False, "姓名长度不能超过50个字符"
    
    checkin_id = data.get('checkin_id', '')
    if not checkin_id:
        return False, "签到ID无效"
    
    try:
        latitude = float(data.get('latitude', 0))
        longitude = float(data.get('longitude', 0))
        
        if not (-90 <= latitude <= 90):
            return False, "纬度范围无效"
        if not (-180 <= longitude <= 180):
            return False, "经度范围无效"
            
    except (ValueError, TypeError):
        return False, "经纬度格式错误"
    
    return True, ""

# ==================== 路由定义 ====================

@app.route('/')
def index():
    """
    首页路由
    显示系统主界面
    """
    return render_template('index.html')

@app.route('/generate_qr')
def generate_qr():
    """
    生成签到二维码
    返回包含二维码的页面
    """
    try:
        # 生成唯一的签到ID
        checkin_id = str(uuid.uuid4())
        
        # 获取服务器URL（支持公网地址）
        server_url = get_server_url()
        
        # 创建签到URL
        checkin_url = f"{server_url}/checkin/{checkin_id}"
        
        # 生成二维码
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=5
        )
        qr.add_data(checkin_url)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        
        # 保存二维码图片
        qr_filename = f'{checkin_id}.png'
        qr_path = os.path.join(QRCODE_DIR, qr_filename)
        img.save(qr_path)
        
        # 返回相对路径用于模板
        qr_display_path = os.path.join('static', 'qrcodes', qr_filename)
        
        logger.info(f"生成签到二维码: {checkin_id}, URL: {checkin_url}")
        return render_template('generate_qr.html', 
                             checkin_id=checkin_id, 
                             qr_path=qr_display_path,
                             server_url=server_url)
    except Exception as e:
        logger.error(f"生成二维码失败: {e}")
        return render_template('generate_qr.html', 
                             checkin_id=None, 
                             qr_path=None,
                             error="生成二维码失败，请重试")

@app.route('/checkin/<checkin_id>')
def checkin_page(checkin_id):
    """
    签到页面
    Args:
        checkin_id: 签到ID
    """
    return render_template('checkin.html', checkin_id=checkin_id)

@app.route('/api/checkin', methods=['POST'])
def api_checkin():
    """
    处理签到API请求
    接收签到数据并保存
    """
    try:
        data = request.json
        
        # 验证数据
        is_valid, error_msg = validate_checkin_data(data)
        if not is_valid:
            return jsonify({'success': False, 'message': error_msg})
        
        name = data['name'].strip()
        checkin_id = data['checkin_id']
        latitude = float(data['latitude'])
        longitude = float(data['longitude'])
        
        # 获取地点名称
        location = get_location_name(latitude, longitude)
        
        # 创建签到记录
        record = {
            'id': str(uuid.uuid4()),
            'name': name,
            'checkin_id': checkin_id,
            'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'latitude': latitude,
            'longitude': longitude,
            'location': location
        }
        
        # 保存签到记录
        attendance_data = load_attendance_data()
        attendance_data.append(record)
        save_attendance_data(attendance_data)
        
        logger.info(f"签到成功: {name} at {location}")
        return jsonify({
            'success': True, 
            'message': f'{name} 签到成功！',
            'data': record
        })
        
    except Exception as e:
        logger.error(f"处理签到失败: {e}")
        return jsonify({
            'success': False, 
            'message': '签到失败，请稍后重试'
        })

@app.route('/attendance_list')
def attendance_list():
    """
    签到列表页面
    显示所有签到记录
    """
    attendance_data = load_attendance_data()
    return render_template('attendance_list.html', records=attendance_data)

@app.route('/api/attendance')
def api_attendance():
    """
    获取签到数据API
    返回所有签到记录
    """
    try:
        attendance_data = load_attendance_data()
        return jsonify({
            'success': True, 
            'data': attendance_data,
            'count': len(attendance_data)
        })
    except Exception as e:
        logger.error(f"获取签到数据失败: {e}")
        return jsonify({
            'success': False, 
            'message': '获取数据失败',
            'data': []
        })

@app.route('/api/clear', methods=['POST'])
def api_clear():
    """
    清空签到数据API
    删除所有签到记录
    """
    try:
        save_attendance_data([])
        logger.info("签到数据已清空")
        return jsonify({
            'success': True, 
            'message': '签到数据已清空'
        })
    except Exception as e:
        logger.error(f"清空数据失败: {e}")
        return jsonify({
            'success': False, 
            'message': '清空数据失败'
        })

@app.errorhandler(404)
def not_found(error):
    """404错误处理"""
    return jsonify({'success': False, 'message': '页面不存在'}), 404

@app.errorhandler(500)
def internal_error(error):
    """500错误处理"""
    logger.error(f"服务器错误: {error}")
    return jsonify({'success': False, 'message': '服务器内部错误'}), 500

# ==================== 应用启动 ====================

if __name__ == '__main__':
    # 初始化应用
    init_app()
    
    # 云端部署时使用环境变量中的端口
    cloud_port = int(os.environ.get('PORT', PORT))
    
    # 启动Flask应用
    logger.info(f"启动扫码签到系统: http://127.0.0.1:{cloud_port}")
    app.run(debug=False, host=HOST, port=cloud_port)