"""Threads-only read/prepare gate. Canonical cards are never modified.
Reviewed PNGs are exact byte allowlists; other dates use the approved static
background renderer in a separate folder, never the FLUX source selector.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, re, shutil, sys, tempfile
from pathlib import Path
from PIL import Image, ImageStat
import requests
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
REVIEW='config/threads_legacy_png_review.json'
SCHEMA='threads-static-carousel-v1'
# 디자인 스위치: {"design":"bold"}이면 새 디자인, 그 밖의 값·파일 없음·파일 오류는 모두 예전 디자인.
DESIGN='config/threads_card_design.json'
SOURCES={'static_jpeg':'existing_approved_static_backgrounds','bold_jpeg':'zodiac_cardnews_bold'}
RAW='https://raw.githubusercontent.com/gsdo1004-cloud/sajufortune-cards'
def need(ok,msg):
    if not ok:raise ValueError(msg)
def day_check(day):need(dt.date.fromisoformat(day).isoformat()==day,'invalid date')
def digest(data):return hashlib.sha256(data).hexdigest()
def file_hash(p):return digest(p.read_bytes())
def hold_new_gate(root):need(not (root/'scripts/zodiac_publish_guard.py').exists(),'signed PR25 release guard present; integrate before using this route')
def review(day,root):
    p=root/REVIEW
    return json.loads(p.read_text(encoding='utf-8')).get(day) if p.exists() else None
def design(root):
    try:value=json.loads((root/DESIGN).read_text(encoding='utf-8')).get('design')
    except FileNotFoundError:return 'classic'
    except (OSError,ValueError,AttributeError) as e:print('::warning::card design switch unreadable; classic used:',type(e).__name__);return 'classic'
    return 'bold' if value=='bold' else 'classic'
def image_size(mode):return (1080,1350) if mode=='bold_jpeg' else (1080,1920)
def safe_image(p,fmt,size=(1080,1920)):
    need(p.is_file() and not p.is_symlink() and 60000<=p.stat().st_size<=8*1024*1024,'invalid card size or path: '+p.name)
    with Image.open(p) as im:im.verify()
    with Image.open(p) as im:
        need(im.format==fmt and im.size==size,'invalid card format/dimensions: '+p.name)
        need(max(ImageStat.Stat(im.convert('RGB').resize((128,128))).stddev)>10,'blank card: '+p.name)
def expected_names(mode):return [f'card_{i:02d}.'+('png' if mode=='reviewed_png' else 'jpg') for i in range(1,5 if mode=='reviewed_png' else 7)]
def validate_review(day,root,entry):
    need(entry.get('date')==day and entry.get('review')=='visual_12_signs_complete' and entry.get('source')=='legacy_canonical_png','invalid review identity')
    names=expected_names('reviewed_png');need(list(entry.get('sha256',{}))==names,'incomplete review')
    folder=root/'cards'/day;need(not (folder/'flux_backgrounds_applied.json').exists(),'FLUX-applied source not eligible');need(not (root/'assets/flux_daily'/day).exists(),'FLUX source exists; reviewed PNG route held')
    actual=sorted(p.name for p in folder.glob('card_*.png'));need(actual in (names,names+['card_05.png']) and not list(folder.glob('card_*.jpg')),'mixed or changed reviewed inventory')
    for name in names:
        p=folder/name;safe_image(p,'PNG');need(file_hash(p)==entry['sha256'][name],'review hash mismatch: '+name)
    return [folder/n for n in names]
def verify(day,root=ROOT):
    day_check(day);hold_new_gate(root);folder=root/'threads_cards'/day
    need(folder.is_dir() and not folder.is_symlink(),'missing isolated Threads folder');m=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    need(m.get('schema')==SCHEMA and m.get('date')==day and m.get('mode') in ('reviewed_png',*SOURCES),'invalid manifest')
    mode=m['mode'];names=expected_names(mode);need(list(m.get('sha256',{}))==names,'invalid manifest inventory');need(set(p.name for p in folder.iterdir())==set(names)|{'manifest.json'},'unexpected file in isolated folder')
    if mode=='reviewed_png':
        entry=review(day,root);need(entry is not None and entry['sha256']==m['sha256'],'missing or changed reviewed approval')
        # Exact reviewed copies stay immutable; canonical inputs may later grow.
        need(entry.get('date')==day and entry.get('review')=='visual_12_signs_complete','review date/status mismatch')
    else:
        need(m.get('source')==SOURCES[mode] and m.get('generative_calls')==0,'unapproved static source')
    need(len(set(m['sha256'].values()))==len(names),'duplicate card content')
    for name in names:
        p=folder/name;safe_image(p,'PNG' if mode=='reviewed_png' else 'JPEG',image_size(mode));need(file_hash(p)==m['sha256'][name],'asset hash mismatch: '+name)
    print('[PASS]',day,mode,len(names),'isolated Threads cards verified');return [folder/n for n in names]
def build_bold(day,work):
    """새 디자인 6장. 하나라도 이상하면 False → 따로 마련한 빈 폴더에 예전 디자인으로 만든다."""
    try:
        work.mkdir()
        from zodiac_cardnews_bold import build
        build(day,work);names=expected_names('bold_jpeg')
        need(set(p.name for p in work.iterdir())==set(names),'incomplete renderer output')
        for name in names:safe_image(work/name,'JPEG',image_size('bold_jpeg'))
        need(len({file_hash(work/n) for n in names})==len(names),'duplicate card content')
        return True
    except Exception as e:
        print(f'::warning::bold card design failed; classic used: {type(e).__name__}: {e}')
        return False
def prepare(day,root=ROOT):
    day_check(day);hold_new_gate(root);target=root/'threads_cards'/day
    canonical=root/'cards'/day;published=(canonical/'threads_pub_carousel.json').exists()
    if target.exists():
        paths=verify(day,root)
        # 새 디자인으로 만들어 두었지만 게시 전에 스위치를 껐다면 예전 디자인으로 다시 만든다.
        if published or json.loads((target/'manifest.json').read_text(encoding='utf-8'))['mode']!='bold_jpeg' or design(root)=='bold':return paths
        print('[SWITCH OFF]',day,'unpublished bold cards are rebuilt as classic')
    need(not published,'already published; no new assets')
    entry=review(day,root);target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.threads-stage-',dir=target.parent) as td:
        work=Path(td)/day;work.mkdir()
        if entry is not None:
            for p in validate_review(day,root,entry):shutil.copyfile(p,work/p.name)
            mode='reviewed_png';source='legacy_canonical_png'
        elif design(root)=='bold' and build_bold(day,Path(td)/'bold'):
            work=Path(td)/'bold';mode='bold_jpeg';source=SOURCES[mode]
        else:
            # Explicitly independent old photo bank; unknown/mixed canonical assets are never copied or overwritten.
            from zodiac_cardnews_tpl import build
            build(day,output_dir=work,legacy_only=True)
            (work/'visual_style.json').unlink(missing_ok=True)
            mode='static_jpeg';source=SOURCES[mode]
        names=expected_names(mode);need(set(p.name for p in work.iterdir())==set(names),'incomplete renderer output')
        for name in names:safe_image(work/name,'PNG' if mode=='reviewed_png' else 'JPEG',image_size(mode))
        m={'schema':SCHEMA,'date':day,'mode':mode,'source':source,'generative_calls':0,'sha256':{n:file_hash(work/n) for n in names}}
        (work/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if target.exists():target.rename(Path(td)/'switched_off')
        work.rename(target)
    return verify(day,root)
def public_urls(day,commit,root=ROOT):
    need(bool(re.fullmatch('[0-9a-f]{40}',commit)),'immutable asset commit required')
    paths=verify(day,root);urls=[]
    for p in paths:
        url=f'{RAW}/{commit}/threads_cards/{day}/{p.name}'
        with requests.get(url,stream=True,timeout=30) as r:
            r.raise_for_status();data=bytearray()
            for chunk in r.iter_content(128*1024):
                data.extend(chunk);need(len(data)<=8*1024*1024,'remote asset exceeds limit')
        need(digest(data)==file_hash(p),'remote bytes differ: '+p.name);urls.append(url)
    print('[PASS]',day,'public immutable asset bytes match',len(urls));return urls
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('mode',choices=['prepare','verify','public']);a.add_argument('date');a.add_argument('--commit',default='');x=a.parse_args()
    if x.mode=='prepare':prepare(x.date)
    elif x.mode=='verify':verify(x.date)
    else:public_urls(x.date,x.commit)
