import ast
from pathlib import Path

def kakao_nickname(profile):
    account = profile.get('kakao_account') or {}
    for source in (account.get('profile'), profile.get('properties')):
        value = source.get('nickname') if isinstance(source, dict) else None
        if isinstance(value, str) and value.strip():
            return ' '.join(value.split())[:100]
    return None

def patch(s):
    import inspect
    old="            name = (str(profile.get('name') or 'Google 사용자') if provider == 'google' else '카카오 사용자')[:100]"
    if s.count(old)!=1 or 'def kakao_nickname(' in s: raise ValueError('이미 적용됐거나 원본이 다릅니다.')
    s=s.replace('def register_oauth(',inspect.getsource(kakao_nickname)+'\n\ndef register_oauth(',1).replace(old,"            nickname = kakao_nickname(profile) if provider == 'kakao' else None\n"+old.replace("else '카카오 사용자'","else (nickname or '카카오 사용자')"))
    nodes=[n for n in ast.walk(ast.parse(s)) if isinstance(n,ast.Assign) and ast.unparse(n.targets[0])=='identity' and 'SELECT user_id' in ast.unparse(n) and 'oauth_identities' in ast.unparse(n)]
    if len(nodes)!=1: raise ValueError('계정 조회 코드가 달라 중단했습니다.')
    lines=s.splitlines(True); n=nodes[0]
    lines.insert(n.end_lineno,'''            if nickname and identity:
                conn.execute('UPDATE users SET name=? WHERE id=?', (nickname, identity['user_id']))
''')
    result=''.join(lines);compile(result,'oauth_routes.py','exec');return result

if __name__=='__main__':
    p=Path(__file__).with_name('oauth_routes.py');s=p.read_text(encoding='utf8');result=patch(s)
    with p.with_suffix('.py.bak').open('x',encoding='utf8') as backup: backup.write(s)
    tmp=p.with_suffix('.py.tmp');tmp.write_text(result,encoding='utf8');tmp.replace(p);print('oauth_routes.py 수정 완료')
