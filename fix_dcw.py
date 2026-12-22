from pathlib import Path
import hashlib
p=Path(__file__).with_name('main.py')
b=p.read_bytes()
if hashlib.sha1(b).hexdigest()!='0bf0473abacce1d33fd70e97c1536852ab9a5a81': raise SystemExit('Drive 원본과 다릅니다. 변경 중단')
s=b.decode()
a=s.index('                image_path = os.path.join(tempfile.gettempdir(), "dutchpay-friend-qr.png")');z=s.index('            except Exception',a)
s=s[:a]+'''                from kivy.graphics.texture import Texture
                value=data['qr_value']
                if not isinstance(value,str) or not value.startswith('dutchpay://friend?code=') or not value.split('=',1)[1]:
                    raise ValueError('초대 코드가 비어 있거나 형식이 달라요.')
                qr=qrcode.QRCode(border=4)
                qr.add_data(value)
                qr.make(fit=True)
                rows=qr.get_matrix()
                n=len(rows)
                pixels=b''.join(b'\\x00'*3 if cell else b'\\xff'*3 for row in reversed(rows) for cell in row)
                tex=Texture.create(size=(n,n),colorfmt='rgb')
                tex.blit_buffer(pixels,colorfmt='rgb',bufferfmt='ubyte')
                tex.mag_filter='nearest'
                tex.min_filter='nearest'
                card=BoxLayout(orientation='vertical',padding=dp(16),spacing=dp(8))
                card.add_widget(make_label('내 친구 추가 QR',17,True,size_hint_y=None,height=dp(32)))
                card.add_widget(Image(texture=tex,allow_stretch=True,keep_ratio=True))
                popup=Popup(title='',content=card,size_hint=(.86,.65),separator_height=0,background='',background_color=(1,1,1,1))
                ref_button(card,'닫기',lambda *_:popup.dismiss(),REF_BLUE,height=44)
                popup.open()
'''+s[z:]
a=s.index('        guide=',s.index('    def open_camera(',s.index('class CameraScreen')));z=s.index('    def open_camera_preview',a)
s=s[:a]+'''        if getattr(self,'_taking',False): return
        box=BoxLayout(orientation='vertical',padding=dp(18),spacing=dp(8))
        dlg=Popup(title='',content=box,size_hint=(.92,.72),background='',background_color=(1,1,1,1),separator_height=0)
        box.add_widget(make_label('영수증 촬영',18,True))
        box.add_widget(make_label('메뉴와 금액 인식을 위해 사진을 서버로 보내요. 개인정보는 가려 주세요. 카메라 권한 대신 갤러리에서 선택할 수도 있어요.',14))
        def proceed(*_):
            dlg.dismiss()
            if platform=='android': self.capture_android()
            else:
                try: self.open_camera_preview()
                except Exception: show_message('카메라','갤러리에서 선택해 주세요.')
        ref_button(box,'확인하고 촬영',proceed,REF_BLUE)
        ref_button(box,'취소',lambda *_:dlg.dismiss(),REF_WHITE,REF_MUTED)
        dlg.open()

    def capture_android(self):
        if getattr(self,'_taking',False): return
        self._taking=True
        path=None
        def finish(ok=False,msg=''):
            self._taking=False
            try: activity.unbind(on_activity_result=result)
            except Exception: pass
            try:
                if ok and path and os.path.isfile(path) and os.path.getsize(path):
                    self.process_image_file(path)
                    return
                if path and os.path.exists(path): os.remove(path)
            except Exception: msg='사진을 읽지 못했어요.'
            if msg or ok: show_message('영수증 촬영',msg or '저장된 사진이 없어요.')
        def result(code,status,intent):
            if code==4831: Clock.schedule_once(lambda dt:finish(status==-1),0)
        try:
            from android import activity
            from android.permissions import Permission,check_permission,request_permissions
            from android.runnable import run_on_ui_thread
            from jnius import autoclass as J
            @run_on_ui_thread
            def launch():
                nonlocal path
                try:
                    act=J('org.kivy.android.PythonActivity').mActivity
                    file=J('java.io.File').createTempFile('receipt_', '.jpg',act.getCacheDir())
                    path=str(file.getAbsolutePath())
                    uri=J('androidx.core.content.FileProvider').getUriForFile(act,str(act.getPackageName())+'.fileprovider',file)
                    intent=J('android.content.Intent')('android.media.action.IMAGE_CAPTURE')
                    intent.putExtra('output',uri)
                    intent.setClipData(J('android.content.ClipData').newRawUri('receipt',uri))
                    intent.addFlags(3)
                    act.startActivityForResult(intent,4831)
                except Exception:
                    import traceback
                    traceback.print_exc()
                    Clock.schedule_once(lambda dt:finish(False,'카메라를 열지 못했어요. 갤러리를 이용해 주세요.'))
            activity.bind(on_activity_result=result)
            if check_permission(Permission.CAMERA): launch()
            else:
                def granted(names,values):
                    Clock.schedule_once(lambda dt:launch() if values and all(values) else finish(False,'카메라 권한이 필요해요.'))
                request_permissions([Permission.CAMERA],granted)
        except Exception: finish(False,'카메라 준비에 실패했어요.')

'''+s[z:]
compile(s,'main.py','exec')
with p.with_suffix('.py.bak').open('xb') as f:f.write(b)
t=p.with_suffix('.tmp');t.write_bytes(s.encode());t.replace(p)
print('main.py 수정 완료')
