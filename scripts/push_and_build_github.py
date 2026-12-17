#!/usr/bin/env python3
"""
Pure-Python GitHub Repository Pusher, Actions Trigger & Artifact Downloader (no git.exe required).
Uploads overlay as a single tar.gz archive (~10 API calls total -> 5 seconds, zero rate limit!).
"""
import argparse
import base64
import getpass
import io
import json
import os
import ssl
import sys
import tarfile
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile

PORT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OVERLAY_TAR = os.path.join(PORT_DIR, 'overlay', 'mwrt-rax3000m-overlay.tar.gz')
FILES_DIR = os.path.join(PORT_DIR, 'files')

# Exclude raw files/ dir (packed into overlay/mwrt-rax3000m-overlay.tar.gz!) so only ~10 files are uploaded
IGNORE_DIRS = {'files', 'build_openwrt', '.git', '__pycache__', 'output_firmware', 'optional_assets'}
IGNORE_FILES = {'mwrt-rax3000m-overlay.tar.gz', '.DS_Store', 'Thumbs.db'}
EXEC_PREFIXES = (
    'etc/init.d/',
    'etc/uci-defaults/',
    'etc/hotplug.d/',
    'www/cgi-bin/',
    'usr/bin/',
    'usr/sbin/',
    'usr/libexec/',
)

def pack_overlay_archive():
    """Ensure overlay/mwrt-rax3000m-overlay.tar.gz is up-to-date from files/ with clean POSIX perms."""
    os.makedirs(os.path.dirname(OVERLAY_TAR), exist_ok=True)
    count = 0
    with tarfile.open(OVERLAY_TAR, 'w:gz', compresslevel=9) as tf:
        for dirpath, _, filenames in os.walk(FILES_DIR):
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, FILES_DIR).replace('\\', '/')
                ti = tf.gettarinfo(full, arcname='./' + rel)
                ti.uid = 0
                ti.gid = 0
                ti.uname = 'root'
                ti.gname = 'root'
                if any(rel.startswith(p) for p in EXEC_PREFIXES) and not rel.endswith(('.json', '.conf', '.pem', '.pub', '.md')):
                    ti.mode = 0o755
                else:
                    ti.mode = 0o644
                with open(full, 'rb') as f:
                    tf.addfile(ti, f)
                count += 1
    sz_mb = os.path.getsize(OVERLAY_TAR) / 1024 / 1024
    print(f'已将 {count} 个移植文件打包为单个归档: overlay/mwrt-rax3000m-overlay.tar.gz ({sz_mb:.2f} MB)')

def _build_ssl_context():
    ctx = ssl.create_default_context()
    try:
        ctx.load_default_certs()
    except Exception:
        pass
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return ctx

SSL_CTX = _build_ssl_context()

def api(method, url, token, body=None, raw_bytes=False):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    for attempt in range(6):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header('Authorization', f'Bearer {token}')
        req.add_header('Accept', 'application/vnd.github+json')
        req.add_header('X-GitHub-Api-Version', '2022-11-28')
        req.add_header('User-Agent', 'rax3000m-mwrt-port-uploader')
        if data is not None:
            req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req, timeout=180, context=SSL_CTX) as resp:
                raw = resp.read()
                if raw_bytes:
                    return resp.status, raw
                return resp.status, (json.loads(raw.decode('utf-8')) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode('utf-8', errors='replace')
            if e.code in (403, 429) and ('rate limit' in raw.lower() or 'retry-after' in [h.lower() for h in e.headers.keys()]):
                wait = int(e.headers.get('Retry-After', '30'))
                wait = max(wait, 20)
                print(f'  GitHub 限流冷却中（HTTP {e.code}），自动等待 {wait} 秒后重试（第 {attempt+1}/6 次）...')
                time.sleep(wait)
                continue
            return e.code, {'error': raw}
        except (urllib.error.URLError, OSError) as e:
            print(f'  本机网络/DNS 瞬时波动（{e}），10 秒后自动重连（第 {attempt+1}/6 次）...')
            time.sleep(10)
            continue
    return 403, {'error': 'Rate limit persisted after 6 retries'}

def collect_files():
    items = []
    for dirpath, dirnames, filenames in os.walk(PORT_DIR):
        rel_dir = os.path.relpath(dirpath, PORT_DIR).replace('\\', '/')
        if rel_dir == '.':
            dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        else:
            dirnames[:] = [d for d in dirnames if d not in {'__pycache__', '.git'}]
        for fn in sorted(filenames):
            if rel_dir == '.' and fn in IGNORE_FILES:
                continue
            if fn.endswith('.tmp') or fn in {'.DS_Store', 'Thumbs.db'}:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, PORT_DIR).replace('\\', '/')
            mode = '100755' if (rel.startswith('scripts/') and rel.endswith(('.sh', '.py'))) else '100644'
            items.append((rel, full, mode))
    return items

def wait_and_download(owner, repo, token, out_dir, expected_sha=None):
    print('\n[4/4] 正在等待 GitHub Actions 启动并监听编译进度（约 25-45 分钟，可随时 Ctrl+C 退出并在网页查看）...')
    run_id = None
    run_url = f'https://github.com/{owner}/{repo}/actions'
    for _ in range(24):
        time.sleep(5)
        st, data = api('GET', f'https://api.github.com/repos/{owner}/{repo}/actions/runs?per_page=5', token)
        if st == 200 and data.get('workflow_runs'):
            for r in data['workflow_runs']:
                if expected_sha and r.get('head_sha') != expected_sha:
                    continue
                run_id = r['id']
                run_url = r['html_url']
                print(f'已检测到云编译任务 #{r["run_number"]}: {run_url}')
                break
            if run_id:
                break
    if not run_id:
        print(f'尚未检测到运行中的任务，请直接打开网页查看: {run_url}')
        return

    while True:
        st, r = api('GET', f'https://api.github.com/repos/{owner}/{repo}/actions/runs/{run_id}', token)
        if st != 200:
            time.sleep(20)
            continue
        status = r.get('status')
        concl = r.get('conclusion')
        ts = time.strftime('%H:%M:%S')
        print(f'  [{ts}] 状态: {status} | 结果: {concl or "进行中..."}')
        if status == 'completed':
            if concl != 'success':
                print(f'编译未成功（conclusion={concl}），请打开日志排查: {run_url}')
                return
            break
        time.sleep(30)

    st, arts = api('GET', f'https://api.github.com/repos/{owner}/{repo}/actions/runs/{run_id}/artifacts', token)
    if st != 200 or not arts.get('artifacts'):
        print(f'编译成功，但未获取到产物列表，请前往网页下载: {run_url}')
        return

    os.makedirs(out_dir, exist_ok=True)
    for art in arts['artifacts']:
        name = art['name']
        dl_url = art['archive_download_url']
        print(f'正在下载固件产物 {name} ({art["size_in_bytes"]/1024/1024:.2f} MB)...')
        st, zbytes = api('GET', dl_url, token, raw_bytes=True)
        if st == 200:
            with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
                zf.extractall(out_dir)
            print(f'已解压全部固件文件至: {out_dir}')
            for fn in sorted(os.listdir(out_dir)):
                fp = os.path.join(out_dir, fn)
                if os.path.isfile(fp):
                    print(f'  -> {fn} ({os.path.getsize(fp)/1024/1024:.2f} MB)')
        else:
            print(f'下载失败 HTTP {st}，请前往网页手动下载: {run_url}')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default='', help='GitHub 仓库名（如 rax3000m-mwrt-port 或 owner/repo）')
    ap.add_argument('--private', action='store_true', help='若仓库不存在则创建为私有仓库')
    ap.add_argument('--profile', default='', choices=['', 'balanced', 'lite', 'openclash'])
    ap.add_argument('--watch', action='store_true', help='推送后等待云编译完成并自动下载 .bin 固件')
    ap.add_argument('--interactive', action='store_true', help='交互式向导模式')
    args = ap.parse_args()

    token = os.environ.get('GITHUB_TOKEN', '').strip() or os.environ.get('GH_TOKEN', '').strip()
    if not token:
        print('===================================================================')
        print('  RAX3000M NAND 固件一键推送 GitHub & 云编译工具（单归档极速版）')
        print('===================================================================')
        print('提示：需要 GitHub Classic PAT（勾选 repo + workflow 权限）。')
        open_tk = input('是否自动在浏览器打开 GitHub Token 生成页面？[y/N]: ').strip().lower()
        if open_tk == 'y':
            webbrowser.open('https://github.com/settings/tokens/new?scopes=repo,workflow&description=rax3000m-mwrt-build')
        token = getpass.getpass('请粘贴你的 GitHub Token（输入时隐藏不回显，回车确认）: ').strip()
    if not token:
        print('错误：未提供 GITHUB_TOKEN，已取消。', file=sys.stderr)
        sys.exit(1)

    st, me = api('GET', 'https://api.github.com/user', token)
    if st != 200:
        print(f'错误：GitHub 鉴权失败 (HTTP {st})。\n{me}', file=sys.stderr)
        sys.exit(1)
    login = me['login']
    print(f'\n[1/4] 登录成功：@{login}')

    repo_arg = args.repo
    if not repo_arg:
        repo_arg = input('请输入目标仓库名（默认 rax3000m-mwrt-port，已存在则直接更新）: ').strip() or 'rax3000m-mwrt-port'
    if '/' in repo_arg:
        owner, repo = repo_arg.split('/', 1)
    else:
        owner, repo = login, repo_arg

    profile = args.profile
    if not profile:
        print('\n请选择编译档位：')
        print('  1) balanced  — 推荐平衡版（Mwrt 全套 + 5G + PassWall2/sing-box 单核，约 56MB）')
        print('  2) lite      — 极简纯净版（Mwrt 全套 + 5G，无代理核心，约 38MB）')
        print('  3) openclash — OpenClash 单核版（Mwrt 全套 + 5G + OpenClash/mihomo，约 60MB）')
        sel = input('输入编号 [默认 1]: ').strip() or '1'
        profile = {'1': 'balanced', '2': 'lite', '3': 'openclash'}.get(sel, 'balanced')

    # Pack all 862 overlay files into a single archive (only ~11 files uploaded total -> zero rate limit!)
    pack_overlay_archive()

    # Ensure repo exists
    st, rinfo = api('GET', f'https://api.github.com/repos/{owner}/{repo}', token)
    if st == 404:
        print(f'仓库 {owner}/{repo} 不存在，正在自动创建...')
        st, rinfo = api('POST', 'https://api.github.com/user/repos', token, {
            'name': repo,
            'private': args.private,
            'auto_init': True,
            'description': 'Mwrt 5.1.1169-24 port & NAND/RAM optimization kit for CMCC RAX3000M NAND (192.168.6.1)'
        })
        if st not in (200, 201):
            print(f'错误：创建仓库失败 (HTTP {st}): {rinfo}', file=sys.stderr)
            sys.exit(1)
        time.sleep(2)
    elif st != 200:
        print(f'错误：无法访问仓库 {owner}/{repo} (HTTP {st}): {rinfo}', file=sys.stderr)
        sys.exit(1)

    default_branch = rinfo.get('default_branch', 'main')
    st, ref = api('GET', f'https://api.github.com/repos/{owner}/{repo}/git/ref/heads/{default_branch}', token)
    if st != 200:
        api('PUT', f'https://api.github.com/repos/{owner}/{repo}/contents/README.md', token, {
            'message': 'Initial commit',
            'content': base64.b64encode(b'# rax3000m-mwrt-port\n').decode('ascii'),
            'branch': 'main'
        })
        default_branch = 'main'
        time.sleep(1)
        st, ref = api('GET', f'https://api.github.com/repos/{owner}/{repo}/git/ref/heads/{default_branch}', token)
    parent_sha = ref['object']['sha']

    files = collect_files()
    print(f'\n[2/4] 正在极速上传 {len(files)} 个核心文件（含打包后的 862 个移植文件）到 {owner}/{repo} ...')
    tree_entries = []
    for idx, (rel, full, mode) in enumerate(files, 1):
        raw = open(full, 'rb').read()
        print(f'  [{idx}/{len(files)}] 上传 {rel} ({len(raw)/1024:.1f} KB)...')
        st, blob = api('POST', f'https://api.github.com/repos/{owner}/{repo}/git/blobs', token, {
            'content': base64.b64encode(raw).decode('ascii'),
            'encoding': 'base64'
        })
        if st != 201:
            print(f'错误：上传 {rel} 失败 (HTTP {st}): {blob}', file=sys.stderr)
            sys.exit(1)
        tree_entries.append({'path': rel, 'mode': mode, 'type': 'blob', 'sha': blob['sha']})
        time.sleep(0.3)

    st, tree = api('POST', f'https://api.github.com/repos/{owner}/{repo}/git/trees', token, {'tree': tree_entries})
    if st != 201:
        print(f'错误：创建 Git Tree 失败 (HTTP {st}): {tree}', file=sys.stderr)
        sys.exit(1)

    st, commit = api('POST', f'https://api.github.com/repos/{owner}/{repo}/git/commits', token, {
        'message': f'feat: Mwrt port for CMCC RAX3000M NAND (192.168.6.1, 3D dual-side UI, MT5700/FM350/Huawei 5G, profile={profile})',
        'tree': tree['sha'],
        'parents': [parent_sha]
    })
    if st != 201:
        print(f'错误：创建 Commit 失败 (HTTP {st}): {commit}', file=sys.stderr)
        sys.exit(1)

    st, upd = api('PATCH', f'https://api.github.com/repos/{owner}/{repo}/git/refs/heads/{default_branch}', token, {
        'sha': commit['sha'],
        'force': True
    })
    if st != 200:
        print(f'错误：更新分支 {default_branch} 失败 (HTTP {st}): {upd}', file=sys.stderr)
        sys.exit(1)
    print(f'推送成功！Commit: {commit["sha"][:8]} -> https://github.com/{owner}/{repo}')

    print(f'\n[3/4] 正在触发 GitHub Actions 云编译（档位: {profile}）...')
    time.sleep(2)
    if profile != 'balanced':
        st, _ = api('POST', f'https://api.github.com/repos/{owner}/{repo}/actions/workflows/build-rax3000m-nand.yml/dispatches', token, {
            'ref': default_branch,
            'inputs': {'profile': profile, 'immortalwrt_branch': 'openwrt-24.10-6.6'}
        })
        print(f'手动工作流触发返回 HTTP {st}')
    else:
        print('推送到 main 分支已自动触发 balanced 档位云编译！')

    actions_url = f'https://github.com/{owner}/{repo}/actions'
    print(f'云编译进度页: {actions_url}')
    webbrowser.open(actions_url)

    watch = args.watch
    if args.interactive and not watch:
        ans = input('\n是否保持窗口等待云编译完成并自动下载 .bin 刷机包到本地？[Y/n]: ').strip().lower()
        watch = (ans != 'n')
    if watch:
        wait_and_download(owner, repo, token, os.path.join(PORT_DIR, 'output_firmware'), expected_sha=commit['sha'])

if __name__ == '__main__':
    main()
