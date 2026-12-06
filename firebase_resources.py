"""Usage: python firebase_resources.py google-services.json your.app.package"""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

source, package = sys.argv[1:]
config = json.loads(Path(source).read_text(encoding='utf-8'))
project = config['project_info']
app = next((c for c in config['client'] if c['client_info'].get('android_client_info', {}).get('package_name') == package), None)
if app is None:
    raise SystemExit('등록된 Android 패키지명과 입력한 패키지명이 다릅니다.')
resources = ET.Element('resources')
for key, value in {'google_app_id': app['client_info']['mobilesdk_app_id'], 'gcm_defaultSenderId': project['project_number'], 'project_id': project['project_id'], 'google_api_key': app['api_key'][0]['current_key']}.items():
    ET.SubElement(resources, 'string', name=key, translatable='false').text = value
out = Path('firebase_res/values/dcw_firebase.xml')
out.parent.mkdir(parents=True, exist_ok=True)
ET.ElementTree(resources).write(out, encoding='utf-8', xml_declaration=True)
print(out)
