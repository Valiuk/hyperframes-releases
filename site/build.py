import json,re
d=json.load(open('catalog.json',encoding='utf8'))
s=json.dumps(d,ensure_ascii=False).replace('</','<\\/')
h=open('index.html',encoding='utf8').read()
blk='<script type="application/json" id="data">'+s+'</script>'
if 'id="data"' in h: h=re.sub(r'<script type="application/json" id="data">.*?</script>',lambda m:blk,h,flags=re.S)
else: h=h.replace('\n<script>\n{','\n'+blk+'\n<script>\n{',1)
open('index.html','w',encoding='utf8').write(h)
print(len(d['tools']))

# ---- Публічний catalog.json у корені репо (для Obriy/SynkVela та інших) ----
TYPE={'ae':('ae-plugin','Плагін AE'),'app':('app','Програма'),'web':('web-tool','Веб-інструмент'),'tpl':('ae-template','Шаблон AE')}
HOST={'ae':'After Effects','pr':'Premiere Pro'}
def rel_sorted(t): return sorted([r for r in t.get('releases',[]) if r.get('v')],key=lambda r:r.get('date',''),reverse=True)
def dl_of(r):
    fs=r['files'] if len(r.get('files',[]))>1 else [{'label':'Завантажити','link':r.get('link'),'size':r.get('size')}]
    return [{'label':f.get('label') or 'Завантажити','url':f['link'],'size':f.get('size')} for f in fs if str(f.get('link','')).startswith('https://github.com/')]

# ---- Як встановлювати кожен файл (для Hyperframes Manager) ----
import zipfile as _zf, os as _os, re as _re
_CEP_DST=_re.compile(r'CEP\\extensions\\([^"\\%]+)"')
def _plats(t,m,names=()):
    """На яких системах працює файл: ручне поле platforms у інструмента або за вмістом архіву."""
    if t.get('platforms'): return t['platforms']
    if m.get('kind') in ('app','setup'): return ['win']
    low=[x.lower() for x in names]
    if any(x.endswith(('.exe','.dll')) for x in low): return ['win']
    bats=[x for x in low if x.endswith('.bat') and x.count('/')>0 and not x.endswith('/install.bat')]
    if bats and not any(x.endswith('.sh') for x in low): return ['win']
    return ['win','mac']
def install_meta(url,t,size):
    if t['id']=='hyperframes-manager': return {'kind':'self','platforms':['none']}  # сам менеджер: у менеджері не показується
    m=_install_meta(url,t,size)
    names=[]
    if '/raw/main/' in url and url.endswith('.zip'):
        f='../'+url.split('/raw/main/',1)[1]
        if _os.path.exists(f): names=_zf.ZipFile(f).namelist()
    m['platforms']=_plats(t,m,names)
    return m
def _install_meta(url,t,size):
    m={}
    name=url.rsplit('/',1)[-1]
    if '/raw/main/' in url:
        f='../'+url.split('/raw/main/',1)[1]
        if not _os.path.exists(f) or not f.endswith('.zip'): return {'kind':'files'}
        z=_zf.ZipFile(f); n=z.namelist()
        man=[x for x in n if x.endswith('CSXS/manifest.xml')]
        if man:
            src=man[0][:-len('CSXS/manifest.xml')].rstrip('/')
            x=z.read(man[0]).decode('utf8','replace')
            bid=(_re.search(r'ExtensionBundleId="([^"]+)"',x) or [None,None])[1]
            bver=(_re.search(r'ExtensionBundleVersion="([^"]+)"',x) or [None,None])[1]
            dst=src.split('/')[-1]
            for b in [y for y in n if y.lower().endswith('.bat')]:
                mm=_CEP_DST.search(z.read(b).decode('utf8','replace'))
                if mm and '%' not in mm.group(1): dst=mm.group(1); break
            return {'kind':'cep','src':src,'folder':dst,'bundle_id':bid,'bundle_version':bver}
        if any(y.endswith('manifest.json') for y in n):
            src=[y for y in n if y.endswith('manifest.json')][0].rsplit('/',1)[0]
            return {'kind':'chrome','src':src}
        exes=[y for y in n if y.lower().endswith('.exe')]
        if exes: return {'kind':'app','run':exes[0]}
        if t['kind']=='web':
            h=[y for y in n if y.lower().endswith('.html')]
            return {'kind':'web','open':h[0] if h else None}
        return {'kind':'files'}
    if name.lower().endswith('.exe'):
        m={'kind':'setup'}
        if t.get('app_path'): m['detect']=t['app_path']
        return m
    m={'kind':'files'}
    if size and size>500_000_000: m['optional']=True
    return m
out=[]
for t in d['tools']:
    if t.get('hidden'): continue
    rs=rel_sorted(t)
    if not rs: continue
    r=rs[0]
    files=r['files'] if len(r.get('files',[]))>1 else [{'label':'Завантажити','link':r.get('link'),'size':r.get('size'),'file':r.get('file')}]
    dls=[{'label':f.get('label') or 'Завантажити','url':f['link'],'size':f.get('size'),'install':install_meta(f['link'],t,f.get('size'))} for f in files if str(f.get('link','')).startswith('https://github.com/')]
    if not dls: continue
    names=' '.join(str(f.get('file') or f['link']) for f in files)
    installer=t['kind']=='ae' and t['id']!='extract-layers' or t['id']=='yt-fragment'
    out.append({'id':t['id'],'name':t['name'],'type':TYPE[t['kind']][0],'type_label':TYPE[t['kind']][1],
      'description':t.get('desc',''),'hosts':[HOST[h] for h in t.get('hosts',[])],
      'version':r['v'],'date':r.get('date'),'notes':r.get('notes',''),
      'installer':installer,'warning':t.get('warn'),'downloads':dls,
      **({'guide':t['guide']} if t.get('guide') else {}),**({'models':t['models']} if t.get('models') else {}),
      **({'video':{'url':d['site']['video_base'].rstrip('/')+'/site/'+t['video'],'label':'Як працює'}} if t.get('video') and d['site'].get('video_base') else {}),
      'releases':[{'version':x['v'],'date':x.get('date'),'notes':x.get('notes',''),'downloads':dl_of(x)} for x in rs if dl_of(x)]})
pub={'schema':1,'name':'Hyperframes — інструменти','updated':d['site'].get('updated'),
     'page':'https://claude.ai/artifact/LkP7XP5o5kyAjJY2CzoPMj',
     **({'manager':d['site']['manager']} if d['site'].get('manager') else {}),'tools':out}
json.dump(pub,open('../catalog.json','w',encoding='utf8'),ensure_ascii=False,indent=1)
print('public catalog:',len(out))
