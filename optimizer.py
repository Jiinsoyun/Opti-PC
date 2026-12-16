import os, sys, json, shutil, subprocess, threading, queue, time, ctypes, stat
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import re, hashlib, io, zipfile, ast, tempfile, urllib.request, urllib.error, urllib.parse
from datetime import datetime

APP = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PCOptimizerAI'
APP.mkdir(exist_ok=True)
LOG = APP / 'journal.txt'
PS = r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def powershell(script):
    p = subprocess.run([PS,'-NoProfile','-NonInteractive','-Command', '[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; '+script], capture_output=True, encoding='utf-8', errors='replace', creationflags=FLAGS, timeout=120)
    if p.returncode: raise RuntimeError(p.stderr or p.stdout)
    return p.stdout.strip()

def known_folder(name):
    return Path(powershell('[Environment]::GetFolderPath(\''+name+'\')'))

def safe_regular(p):
    try:
        s=p.lstat()
        return stat.S_ISREG(s.st_mode) and not (getattr(s,'st_file_attributes',0)&0x400)
    except OSError: return False

def walk(root):
    if not root.is_dir() or root.is_symlink() or getattr(root.lstat(),'st_file_attributes',0)&0x400: return
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not Path(base,d).is_symlink() and not getattr(Path(base,d).lstat(),'st_file_attributes',0)&0x400]
        for f in files:
            p=Path(base,f)
            if safe_regular(p): yield p

def human(n): return f'{n/1024**3:.2f} Go' if n>=1024**3 else f'{n/1024**2:.1f} Mo'

VERSION = '2.1.0'
SOURCE = Path(__file__).resolve()
CONFIG = APP / 'update-config.json'
BACKUPS = APP / 'Versions' / hashlib.sha256(str(SOURCE).lower().encode()).hexdigest()[:16]
ASSET = 'PC-Optimizer-AI-update.zip'
MAX_UPDATE = 8 * 1024 * 1024

def version_tuple(value):
    m = re.fullmatch(r'v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value)
    if not m: raise ValueError('Version attendue : v1.2.0 (version stable).')
    return tuple(map(int, m.groups()))

def valid_repo(value):
    value = value.strip()
    if value.startswith('https://github.com/'):
        value = value[len('https://github.com/'):].strip('/')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', value) or value.split('/')[1] in ('.','..'):
        raise ValueError('Indiquez propriétaire/dépôt ou https://github.com/propriétaire/dépôt.')
    return value

def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.pcopt-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)

def config_repo():
    if not CONFIG.exists(): return 'Jiinsoyun/Opti-PC'
    value = json.loads(CONFIG.read_text(encoding='utf-8')).get('repo','')
    return valid_repo(value) if value else ''

def source_version(data):
    tree = ast.parse(data)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets):
            value = ast.literal_eval(node.value)
            if not isinstance(value, str): break
            version_tuple(value); return value
    raise ValueError('Version absente du programme.')

class GithubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if url.scheme != 'https' or url.hostname not in ('github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com') or url.username or url.password or url.port not in (None,443):
            raise ValueError('Redirection non autorisée.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch(url, limit, api=False):
    req = urllib.request.Request(url, headers={'User-Agent':'PCOptimizerAI/'+VERSION,'Accept':'application/vnd.github+json' if api else 'application/octet-stream'})
    opener = urllib.request.build_opener(GithubRedirect())
    with opener.open(req, timeout=20) as resp:
        data = resp.read(limit+1)
    if len(data)>limit: raise ValueError('Téléchargement trop volumineux.')
    return data

def get_release(repo):
    repo = valid_repo(repo)
    try:
        release = json.loads(fetch('https://api.github.com/repos/'+repo+'/releases/latest', 2*1024*1024, True))
    except urllib.error.HTTPError as e:
        if e.code == 404: raise RuntimeError('Dépôt public introuvable ou aucune version stable publiée.') from e
        raise
    tag=release['tag_name']
    if release.get('draft') or release.get('prerelease') or version_tuple(tag)<=version_tuple(VERSION): return None
    assets=[a for a in release.get('assets',[]) if a.get('name')==ASSET and a.get('state')=='uploaded']
    if len(assets)!=1: raise ValueError('Archive de mise à jour absente : '+ASSET)
    a=assets[0]; digest=a.get('digest') or ''; size=a.get('size',0)
    url='https://github.com/'+repo+'/releases/download/'+tag+'/'+ASSET
    if a.get('browser_download_url','').lower()!=url.lower(): raise ValueError('URL de mise à jour inattendue.')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',digest) or not isinstance(size,int) or not 0<size<=MAX_UPDATE:
        raise ValueError('Empreinte SHA-256 absente ou archive trop volumineuse. Installation refusée.')
    return {'repo':repo,'tag':tag,'digest':digest,'size':size,'url':url,'notes':str(release.get('body') or '')[:4000]}

def unpack_update(data, release):
    if len(data)!=release['size'] or 'sha256:'+hashlib.sha256(data).hexdigest()!=release['digest']:
        raise ValueError('Empreinte ou taille incorrecte. Aucun fichier modifié.')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.namelist()!=['optimizer.py']: raise ValueError('Archive non conforme : seul optimizer.py est autorisé.')
        info=z.infolist()[0]
        if info.file_size>MAX_UPDATE or info.is_dir(): raise ValueError('Fichier invalide.')
        code=z.read(info)
    compile(code, 'optimizer.py', 'exec')
    if version_tuple(source_version(code))!=version_tuple(release['tag']): raise ValueError('Version du fichier différente de la version publiée.')
    return code

def replace_source(code):
    compile(code, 'optimizer.py', 'exec')
    source_version(code)
    old=SOURCE.read_bytes()
    backup=BACKUPS / (datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'-v'+source_version(old)+'.py')
    atomic_write(backup,old)
    atomic_write(SOURCE,code)
    return backup


def read_preferences():
    p=APP/'preferences.json'
    if not p.exists():return {}
    value=json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(value,dict):return {}
    return value

def local_chat(prompt,image=None):
    import base64
    cfg=read_preferences(); model=cfg.get('model','qwen2.5:3b')
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,120}',model) or 'cloud' in model.lower():raise ValueError('Un modèle téléchargé localement est requis (pas de modèle cloud).')
    # No proxies or redirects: only loopback, no shell, tools, or execution.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise ValueError('Redirection Ollama interdite.')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        with opener.open('http://127.0.0.1:11434/api/tags',timeout=10) as response:raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError('Liste de modèles trop longue.')
        installed=json.loads(raw).get('models',[])
        match=next((m for m in installed if model in (m.get('name'),m.get('model'))),None)
        if not match or match.get('remote_model') or match.get('remote_host') or not match.get('size',0):raise ValueError('Modèle local non trouvé. Téléchargez-le dans Ollama et utilisez son nom exact.')
    except urllib.error.URLError as e:raise RuntimeError('Ollama indisponible. Consultez le guide.') from e
    message={'role':'user','content':prompt[:8000]}
    if image is not None:
        if len(image)>8*1024*1024:raise ValueError('Image trop volumineuse.')
        message['images']=[base64.b64encode(image).decode('ascii')]
    payload={'model':model,'stream':False,'messages':[{'role':'system','content':'Tu es un assistant Windows 11 en français. Donne des conseils prudents, jamais de suppression ou exécution automatique. Préférences utilisateur : '+str(cfg.get('notes',''))[:2000]},message],'options':{'num_predict':600}}
    request=urllib.request.Request('http://127.0.0.1:11434/api/chat',data=json.dumps(payload).encode('utf-8'),headers={'Content-Type':'application/json'})
    try:
        with opener.open(request,timeout=120) as response:data=response.read(2*1024*1024+1)
    except urllib.error.URLError as e:raise RuntimeError('Ollama indisponible ou modèle non installé. Consultez le guide. '+str(e)) from e
    if len(data)>2*1024*1024:raise ValueError('Réponse trop longue.')
    return str(json.loads(data)['message']['content'])[:16000]

def system_ticks():
    from ctypes import wintypes
    a,b,c=wintypes.FILETIME(),wintypes.FILETIME(),wintypes.FILETIME()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(a),ctypes.byref(b),ctypes.byref(c)):raise ctypes.WinError()
    return tuple((v.dwHighDateTime<<32)+v.dwLowDateTime for v in (a,b,c))

def ram_load():
    class Status(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(k,ctypes.c_ulonglong) for k in ('total','avail','total_page','avail_page','total_virtual','avail_virtual','extended')]
    s=Status(); s.length=ctypes.sizeof(s)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):raise ctypes.WinError()
    return s.load

def gpu_load():
    n=shutil.which('nvidia-smi') or str(Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/nvidia-smi.exe')
    try:
        line=subprocess.check_output([n,'--query-gpu=utilization.gpu,temperature.gpu','--format=csv,noheader,nounits'],encoding='utf-8',errors='replace',creationflags=FLAGS,timeout=5).splitlines()[0]
        v,t=line.split(','); return float(v),float(t)
    except Exception:return None,None

# V2.1: nettoyage ciblé et profil gaming réversible.
TEMP_SUFFIXES = {'.tmp', '.temp', '.dmp', '.etl'}
TEMP_AGE = 7 * 86400
TEMP_BATCH = 150
GAME_STATE = APP / 'gaming-power.json'
HIGH_PERF = '8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c'
GUID = re.compile(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', re.I)

def temp_root():
    return Path(os.environ['LOCALAPPDATA']) / 'Temp'

def ordinary_directory(p):
    try:
        st=p.lstat()
        return stat.S_ISDIR(st.st_mode) and not p.is_symlink() and not (getattr(st,'st_file_attributes',0)&0x400)
    except OSError:return False

def temp_candidate(p, root, cutoff):
    # Refuse les liens, jonctions, fichiers personnels et changements depuis le scan.
    try:
        if p.suffix.lower() not in TEMP_SUFFIXES or not p.is_relative_to(root):return None
        if not ordinary_directory(root) or not safe_regular(p):return None
        for parent in p.parents:
            if not ordinary_directory(parent):return None
            if parent==root:break
        if not p.resolve().is_relative_to(root.resolve()):return None
        st=p.lstat()
        if st.st_mtime>=cutoff or st.st_size<=0:return None
        return (str(p),st.st_size,st.st_mtime_ns,st.st_dev,st.st_ino)
    except (OSError,ValueError):return None

def targeted_temp_scan(root, now=None):
    cutoff=(time.time() if now is None else now)-TEMP_AGE
    if not ordinary_directory(root):return []
    items=[]
    # N'emprunte aucun répertoire de jonction, même en cas d'accès refusé.
    for base,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if ordinary_directory(Path(base,d))]
        for name in files:
            item=temp_candidate(Path(base,name),root,cutoff)
            if item:items.append(item)
    items.sort(key=lambda i:i[1],reverse=True)
    return items[:TEMP_BATCH]

def remove_targeted_temp(items, root, now=None):
    cutoff=(time.time() if now is None else now)-TEMP_AGE
    count=0; freed=0; skipped=[]
    for item in items:
        p=Path(item[0])
        try:
            if temp_candidate(p,root,cutoff)!=tuple(item):
                skipped.append(str(p)+' : modifié ou hors périmètre');continue
            p.unlink(); count+=1; freed+=item[1]
        except OSError as e:skipped.append(str(p)+' : '+str(e))
    return count,freed,skipped

def powercfg(*args):
    exe=Path(os.environ['SystemRoot'])/'System32'/'powercfg.exe'
    p=subprocess.run([str(exe),*args],capture_output=True,encoding='oem',errors='replace',creationflags=FLAGS,timeout=20)
    if p.returncode:raise RuntimeError('powercfg : '+(p.stderr or p.stdout).strip())
    return p.stdout.strip()

def active_power():
    out=powercfg('/getactivescheme'); match=GUID.search(out)
    if not match:raise RuntimeError('Profil actuel non identifié.')
    return match.group().lower(),out

def power_ids():return {m.lower() for m in GUID.findall(powercfg('/list'))}

def saved_game():
    if not GAME_STATE.exists():return None
    value=json.loads(GAME_STATE.read_text(encoding='utf-8'))
    if not isinstance(value,dict) or not isinstance(value.get('previous'),str) or not GUID.fullmatch(value['previous']) or value.get('target')!=HIGH_PERF or value['previous'].lower()==HIGH_PERF:
        raise ValueError('Sauvegarde du profil Gaming invalide. Vérifiez les paramètres d’alimentation Windows.')
    return value['previous'].lower()

def apply_game(previous):
    current,_=active_power()
    if current!=previous or HIGH_PERF not in power_ids() or saved_game() is not None:raise ValueError('Profils modifiés depuis l’analyse. Relancez le diagnostic.')
    atomic_write(GAME_STATE,json.dumps({'previous':previous,'target':HIGH_PERF}).encode('utf-8'))
    # Conserve la sauvegarde même en cas d'échec partiel.
    powercfg('/setactive',HIGH_PERF)
    if active_power()[0]!=HIGH_PERF:raise RuntimeError('Activation non confirmée. Sauvegarde conservée.')

def restore_game(previous, expected):
    if saved_game()!=previous or active_power()[0]!=expected or previous not in power_ids():raise ValueError('Profils modifiés depuis l’analyse. Relancez le diagnostic.')
    if expected!=previous:powercfg('/setactive',previous)
    if active_power()[0]!=previous:raise RuntimeError('Restauration non confirmée. Sauvegarde conservée.')
    GAME_STATE.unlink()

class App:
    def __init__(self, root):
        self.root=root; self.q=queue.Queue(); self.busy=False; self.plan=[]; self.kind=None
        root.title('PC Optimizer AI v'+VERSION+' | Mode sécurisé'); root.geometry('1180x850'); root.minsize(900,700)
        root.configure(bg='#101827'); style=ttk.Style(); style.theme_use('clam')
        style.configure('TButton',padding=5,font=('Segoe UI',10)); style.configure('TLabel',font=('Segoe UI',10)); style.configure('TFrame',background='#101827'); style.configure('TLabel',background='#101827',foreground='#d9e8fc'); style.configure('TButton',background='#24364a',foreground='#e6eefb'); style.map('TButton',background=[('active','#395a79'),('disabled','#273040')],foreground=[('disabled','#8291a3')])
        top=tk.Frame(root,bg='#101827'); top.pack(fill='x',padx=20,pady=15)
        tk.Label(top,text='PC OPTIMIZER AI  v'+VERSION,font=('Segoe UI',24,'bold'),fg='#77cfff',bg='#101827').pack(anchor='w')
        tk.Label(top,text='Windows 11  •  Manuel  •  Confirmation obligatoire',fg='#b8c8dd',bg='#101827',font=('Segoe UI',11)).pack(anchor='w')
        body=tk.Frame(root,bg='#101827'); body.pack(fill='both',expand=True,padx=20,pady=(0,15))
        nav=tk.Frame(body,bg='#101827'); nav.pack(side='left',fill='y',padx=(0,12))
        panel=tk.Frame(body,bg='#101827'); panel.pack(side='right',fill='both',expand=True)
        self.buttons=[]
        updates=ttk.Frame(top); updates.pack(anchor='w',pady=(6,0))
        for label, fn in [('MAJ logiciel', self.app_updates),('Configurer GitHub',self.configure_updates),('Restaurer une version',self.rollback)]:
            b=ttk.Button(updates,text=label,command=fn); b.pack(side='left',padx=(0,5)); self.buttons.append(b)
        quick=ttk.Frame(top); quick.pack(anchor='w',pady=(8,0))
        style.configure('Quick.TButton',font=('Segoe UI',11,'bold'),padding=8,background='#265575',foreground='#ffffff')
        for label,fn in [('Nettoyer les fichiers inutiles',self.clean_direct),('Optimiser pour jouer',self.game_boost),('Quitter le profil Gaming',self.game_restore)]:
            b=ttk.Button(quick,text=label,command=fn,style='Quick.TButton'); b.pack(side='left',padx=(0,6)); self.buttons.append(b)
        for label, fn in [('Tableau de bord',self.dashboard),('Nettoyage temporaire',self.clean),('Démarrage Windows',self.startup),('RAM / processeur',self.performance),('Mode Gaming',self.gaming),('Températures',self.temps),('Gros fichiers',self.large),('Désinstaller un logiciel',self.uninstall),('Réparation Windows',self.repair),('Ranger le bureau',self.desktop),('Mises à jour',self.updates),('Vider la quarantaine',self.purge),('Monitoring en direct',self.live),('Profil Gaming',self.game_profile),('Assistant IA local',self.ai),('IA : proposer un outil',self.ai_route),('Dicter une demande',self.voice),('Préférences IA',self.preferences),('Analyser une capture',self.screen),('Ouvrir une application',self.open_app)]:
            b=ttk.Button(nav,text=label,command=fn,width=25); b.pack(fill='x',pady=1); self.buttons.append(b)
        self.output=tk.Text(panel,bg='#1b283a',fg='#e6eefb',insertbackground='white',font=('Consolas',11),wrap='word',padx=12,pady=12); self.output.pack(fill='both',expand=True); self.output.config(state='disabled')
        row=ttk.Frame(panel); row.pack(fill='x',pady=8)
        self.apply=ttk.Button(row,text='Appliquer le plan',command=self.execute,state='disabled'); self.apply.pack(side='left')
        ttk.Button(row,text='Ouvrir le journal',command=lambda:os.startfile(str(APP))).pack(side='right')
        self.status=tk.StringVar(value='Prêt'); ttk.Label(panel,textvariable=self.status).pack(anchor='w')
        cmd=ttk.Frame(root); cmd.pack(fill='x',padx=20,pady=(0,15)); self.entry=ttk.Entry(cmd); self.entry.pack(side='left',fill='x',expand=True); self.entry.bind('<Return>',lambda e:self.command()); ttk.Button(cmd,text='Lancer la demande',command=self.command).pack(side='left',padx=5)
        self.write('Bienvenue. Dépôt par défaut : Jiinsoyun/Opti-PC. Choisissez un outil ou écrivez « optimise mon PC », « range mon bureau », « températures »…\nLes analyses ne modifient rien. Les actions nécessitent votre accord.'); root.after(100,self.poll)
        root.protocol('WM_DELETE_WINDOW',self.close)
        try:
            if config_repo(): root.after(1000,self.auto_updates)
        except Exception as e: self.write('Configuration des mises à jour invalide : '+str(e))
    def close(self):
        if self.busy: messagebox.showinfo('Opération en cours','Attendez la fin de cette opération avant de fermer.'); return
        self.root.destroy()
    def write(self,s):
        self.output.config(state='normal'); self.output.insert('end',str(s)+'\n'); self.output.see('end'); self.output.config(state='disabled')
    def log(self,s):
        with LOG.open('a',encoding='utf-8') as f:f.write(f'{datetime.now().isoformat(timespec="seconds")} {s}\n')
    def start(self,title,fn):
        if self.busy:return
        self.busy=True; self.plan=[]; self.kind=None; self.apply.config(state='disabled'); self.status.set(title+'…')
        for b in self.buttons:b.config(state='disabled')
        self.output.config(state='normal'); self.output.delete('1.0','end'); self.output.config(state='disabled'); self.write(title)
        def worker():
            try:self.q.put(('result',fn()))
            except Exception as e:self.q.put(('result',(f'Erreur : {e}',None,[])))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                _,(msg,kind,plan)=self.q.get_nowait(); self.write(msg); self.log('Résultat privé non enregistré' if kind=='voice_text' or self.status.get().startswith(('Consultation du modèle local','Analyse locale de capture','Dictée ponctuelle','Proposition IA')) else msg); self.kind=kind; self.plan=plan; self.busy=False; self.status.set('Prêt')
                for b in self.buttons:b.config(state='normal')
                self.apply.config(state='normal' if plan else 'disabled')
                if kind=='ai_route':
                    self.kind=None; self.plan=[]; self.apply.config(state='disabled')
                    actions={'diagnostic':self.dashboard,'nettoyage':self.clean,'demarrage':self.startup,'performance':self.performance,'gaming':self.game_boost,'temperatures':self.temps,'bureau':self.desktop,'updates':self.updates}
                    if plan and plan[0] in actions and messagebox.askyesno('Outil proposé','Afficher le plan '+plan[0]+' ? Aucune modification ne sera effectuée.',default='no'):actions[plan[0]]()
                if kind=='voice_text':
                    self.entry.delete(0,'end'); self.entry.insert(0,msg); self.kind=None; self.plan=[]; self.apply.config(state='disabled')
                if kind=='restart':
                    messagebox.showinfo('Version modifiée',msg+'\nRelancez Lancer.bat.'); self.root.destroy(); return
        except queue.Empty:pass
        self.root.after(100,self.poll)
    def command(self):
        import unicodedata
        s=''.join(c for c in unicodedata.normalize('NFD',self.entry.get().lower()) if unicodedata.category(c)!='Mn')
        for words,fn in [(['mise a jour logiciel','maj logiciel','update logiciel'],self.app_updates),(['bureau'],self.desktop),(['temperature','chauffe'],self.temps),(['quitter le profil gaming','restaurer profil gaming'],self.game_restore),(['gaming','jouer','jeu'],self.game_boost),(['demarrage'],self.startup),(['desinstalle','logiciel'],self.uninstall),(['mise a jour','update'],self.updates),(['repar'],self.repair),(['gros fichier'],self.large),(['nettoi','temporaire','inutile'],self.clean_direct),(['ram','processeur'],self.performance),(['optimis','diagnostic','analyse'],self.dashboard)]:
            if any(w in s for w in words):fn();return
        messagebox.showinfo('Commande','Demande non reconnue. Utilisez Assistant IA local pour une réponse libre. Aucun ordre système libre n’est exécuté.')
    def dashboard(self):
        def run():
            s=powershell('Get-CimInstance Win32_OperatingSystem | Select Caption,TotalVisibleMemorySize,FreePhysicalMemory | Format-List; Get-CimInstance Win32_Processor | Select Name,LoadPercentage | Format-List; Get-CimInstance Win32_VideoController | Select Name,DriverVersion | Format-List; Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | Select DeviceID,@{N="LibreGo";E={[math]::Round($_.FreeSpace/1GB,1)}},@{N="TotalGo";E={[math]::Round($_.Size/1GB,1)}} | Format-Table -AutoSize')
            return s+'\nConseil : vérifiez le démarrage, les fichiers temporaires et les températures avant de modifier quoi que ce soit.',None,[]
        self.start('Diagnostic du PC',run)
    def clean_direct(self):
        def run():
            items=targeted_temp_scan(temp_root())
            total=sum(x[1] for x in items)
            msg=f'{len(items)} fichiers temporaires ciblés — {human(total)} récupérables (taille logique).\nUniquement LocalAppData/Temp : .tmp, .temp, .dmp, .etl de plus de 7 jours. Aucun document, jeu, téléchargement ni cache de shaders ciblé. Fermez vos applications avant de confirmer. Les anciens journaux de diagnostic .dmp/.etl peuvent être utiles : ne les supprimez pas si vous en avez besoin.\nSuppression définitive après double confirmation ; fichiers modifiés/verrouillés ignorés. Maximum 150 fichiers par passage, liste complète ci-dessous.\n\n'
            msg+='\n'.join(human(x[1])+'  '+x[0] for x in items)
            if not items:msg+='Aucun fichier correspondant. Rien à supprimer.'
            return msg,'clean_direct',items
        self.start('Nettoyage ciblé — aperçu avant suppression',run)
    def game_boost(self):
        def run():
            current,desc=active_power(); old=saved_game(); available=power_ids()
            try:
                apps=powershell('Get-Process | Sort-Object WorkingSet64 -Descending | Select -First 10 Name,Id,@{N="RAM_Mo";E={[math]::Round($_.WorkingSet64/1MB)}} | Format-Table -AutoSize')
            except Exception:apps='Liste des processus indisponible.'
            msg=desc+'\n\nApplications/processus gourmands en RAM (à fermer vous-même si inutiles) :\n'+apps+'\n\nMode Jeu Windows : vérifiez via le bouton Mode Gaming. Aucun processus ne sera arrêté, aucun cache de shaders supprimé.\nLe profil Hautes performances peut augmenter consommation et température ; aucun gain de FPS garanti.\n'
            if old:return msg+'Une sauvegarde Gaming existe. Utilisez Quitter le profil Gaming pour la restaurer avant une nouvelle activation.',None,[]
            if current==HIGH_PERF:return msg+'Le profil Hautes performances est déjà actif. Aucun changement.',None,[]
            if HIGH_PERF not in available:return msg+'Profil Hautes performances absent. Aucun profil créé ; ouvrez les paramètres d’alimentation via Profil Gaming.',None,[]
            return msg+'Appliquer le plan active le profil Hautes performances existant et sauvegarde le profil actuel. Utilisez Quitter le profil Gaming après votre session.','game_boost',[current]
        self.start('Optimiser pour jouer — diagnostic et plan',run)
    def game_restore(self):
        def run():
            previous=saved_game(); current,desc=active_power()
            if not previous:return desc+'\nAucun profil Gaming sauvegardé par le logiciel.',None,[]
            if previous not in power_ids():return 'Profil précédent introuvable. Sauvegarde conservée ; vérifiez Windows.',None,[]
            return desc+'\nProfil précédent à rétablir : '+previous+'\nConfirmez pour retrouver votre profil antérieur, même après redémarrage.','game_restore',[(previous,current)]
        self.start('Quitter le profil Gaming',run)

    def clean(self):
        def run():
            root=Path(os.environ['LOCALAPPDATA'])/'Temp'; cutoff=time.time()-7*86400; items=[]
            for p in walk(root):
                try:
                    st=p.stat()
                    if st.st_mtime<cutoff:items.append((str(p),st.st_size,st.st_mtime_ns))
                except OSError:pass
            return f'{len(items)} fichiers temporaires de plus de 7 jours — {human(sum(x[1] for x in items))}\nAucun cache navigateur ni document personnel ciblé.\n'+'\n'.join(x[0] for x in items[:200])+'\n(Aperçu limité à 200 entrées.)','clean',items
        self.start('Analyse des fichiers temporaires',run)
    def purge(self):
        def run():
            root=APP/'Quarantaine'; items=[]
            for p in walk(root):
                if p.name=='manifest.jsonl':continue
                try:
                    st=p.stat(); items.append((str(p),st.st_size,st.st_mtime_ns))
                except OSError:pass
            return f'{len(items)} fichiers en quarantaine — {human(sum(x[1] for x in items))}. La suppression sera définitive et ne passera pas par la corbeille. Vérifiez le contenu avant de confirmer.\n'+'\n'.join(x[0] for x in items[:200]),'purge',items
        self.start('Analyse de la quarantaine',run)
    def startup(self):
        self.start('Applications au démarrage',lambda:(powershell('Get-CimInstance Win32_StartupCommand | Select Name,Location,Command | Format-List')+'\nDésactivez uniquement les applications reconnues dans les paramètres Windows.','settings',['ms-settings:startupapps']))
    def performance(self):
        self.start('Analyse RAM / CPU',lambda:(powershell('Get-Process | Sort-Object WorkingSet64 -Descending | Select -First 15 Name,Id,@{N="RAM_Mo";E={[math]::Round($_.WorkingSet64/1MB)}},CPU | Format-Table -AutoSize')+'\nCPU = temps cumulé, pas un pourcentage instantané. Aucun processus ne sera arrêté.','taskmgr',['taskmgr.exe']))
    def gaming(self):
        self.start('Mode Gaming',lambda:('Ouvre les paramètres du Mode Jeu de Windows. Activez le réglage si nécessaire. Aucun service ni antivirus ne sera désactivé.','settings',['ms-settings:gaming-gamemode']))
    def temps(self):
        def run():
            out=[]; n=shutil.which('nvidia-smi') or str(Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/nvidia-smi.exe')
            try:out.append(subprocess.check_output([n,'--query-gpu=name,temperature.gpu,utilization.gpu','--format=csv'],encoding='utf-8',errors='replace',creationflags=FLAGS,timeout=15))
            except Exception:out.append('Capteur NVIDIA indisponible.')
            try:
                t=powershell('Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select InstanceName,@{N="Celsius";E={[math]::Round($_.CurrentTemperature/10-273.15,1)}} | Format-Table -AutoSize'); out.append('Zones thermiques ACPI (pas nécessairement le CPU) :\n'+t)
            except Exception:out.append('Température CPU non disponible via Windows. Utilisez un moniteur matériel fiable pour la température CPU réelle.')
            return '\n'.join(out),None,[]
        self.start('Lecture des températures',run)
    def large(self):
        if self.busy:return
        folder=filedialog.askdirectory(title='Choisir un dossier à analyser')
        if not folder:return
        def run():
            items=[]
            for p in walk(Path(folder)):
                try:
                    n=p.stat().st_size
                    if n>=100*1024**2:items.append((n,str(p)))
                except OSError:pass
            items.sort(reverse=True)
            return f'{len(items)} fichiers de 100 Mo ou plus. Taille ne signifie pas inutilité. Aucune suppression.\n'+'\n'.join(f'{human(n)}  {p}' for n,p in items[:100]),None,[]
        self.start('Recherche de gros fichiers',run)
    def uninstall(self):
        self.start('Logiciels installés',lambda:(powershell("Get-ItemProperty 'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*','HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*' -ErrorAction SilentlyContinue | Where-Object DisplayName | Sort-Object DisplayName | Select DisplayName,DisplayVersion | Format-Table -AutoSize")+'\nLa liste peut être incomplète. Choisissez vous-même le logiciel à désinstaller dans Windows.','settings',['ms-settings:appsfeatures']))
    def repair(self):
        self.start('Réparation Windows',lambda:('DISM /RestoreHealth puis SFC /scannow. Ces outils Microsoft peuvent modifier les fichiers système. Une fenêtre administrateur s’ouvrira ; Windows demandera votre accord. Le résultat apparaît dans cette fenêtre.','repair',['DISM','SFC']))
    def desktop(self):
        def run():
            root=known_folder('DesktopDirectory'); groups={'.pdf':'Documents','.docx':'Documents','.doc':'Documents','.txt':'Documents','.xlsx':'Documents','.csv':'Documents','.png':'Images','.jpg':'Images','.jpeg':'Images','.webp':'Images','.mp4':'Videos','.mov':'Videos','.zip':'Archives','.7z':'Archives','.rar':'Archives'}; items=[]
            for p in root.iterdir():
                if safe_regular(p) and p.suffix.lower() in groups:
                    st=p.stat(); items.append((str(p),groups[p.suffix.lower()],st.st_mtime_ns,st.st_size))
            return f'{len(items)} fichiers à déplacer dans un nouveau dossier Bureau_Trie. Aucun raccourci ni dossier existant touché.\n'+'\n'.join(f'{Path(p).name} → {g}' for p,g,_,_ in items),'desktop',items
        self.start('Plan de rangement du bureau',run)
    def updates(self):
        self.start('Mises à jour',lambda:(powershell('Get-HotFix | Sort-Object InstalledOn -Descending | Select -First 10 HotFixID,InstalledOn | Format-Table -AutoSize')+'\nHistorique partiel. Ouvrez Windows Update pour vérifier les mises à jour disponibles.','settings',['ms-settings:windowsupdate']))
    def configure_updates(self):
        if self.busy:return
        try: current=config_repo()
        except Exception: current=''
        value=simpledialog.askstring('Dépôt GitHub','Dépôt PUBLIC de confiance (propriétaire/dépôt).\nLaisser vide pour désactiver les vérifications automatiques.',initialvalue=current,parent=self.root)
        if value is None:return
        try:
            repo=valid_repo(value) if value.strip() else ''
            if repo and not messagebox.askyesno('Source de confiance','Les futures mises à jour de '+repo+' pourront exécuter du code sur votre PC. Ne choisissez qu’un dépôt que vous contrôlez ou dont vous vérifiez le code. Confirmer ?',default='no'):return
            atomic_write(CONFIG,json.dumps({'repo':repo}).encode('utf-8'))
            self.plan=[]; self.kind=None; self.apply.config(state='disabled')
            self.write('Dépôt de mise à jour : '+(repo or 'désactivé'))
        except Exception as e:messagebox.showerror('Configuration',str(e))
    def auto_updates(self):
        if not self.busy:self.app_updates(automatic=True)
    def app_updates(self,automatic=False):
        if self.busy:return
        try:repo=config_repo()
        except Exception as e:messagebox.showerror('Configuration',str(e));return
        if not repo:
            if not automatic:messagebox.showinfo('Mises à jour','Configurez d’abord votre dépôt GitHub public.')
            return
        def run():
            release=get_release(repo)
            if not release:return 'Version '+VERSION+' : aucune version stable plus récente.',None,[]
            return ('Version installée : '+VERSION+'\nVersion disponible : '+release['tag']+'\nSource : '+repo+'\nSHA-256 : '+release['digest']+'\n\n'+release['notes']+'\n\nAppliquer le plan pour installer après confirmation. Sauvegarde automatique avant remplacement.','app_update',[release])
        self.start('Recherche de mises à jour du logiciel',run)
    def rollback(self):
        if self.busy:return
        files=sorted(BACKUPS.glob('*.py'),reverse=True)
        if not files:messagebox.showinfo('Restauration','Aucune sauvegarde de version disponible pour cette installation.');return
        path=filedialog.askopenfilename(parent=self.root,title='Choisir une sauvegarde de version',initialdir=str(BACKUPS),filetypes=[('Versions Python','*.py')])
        if not path:return
        p=Path(path).resolve()
        try:
            if p.parent!=BACKUPS.resolve() or not safe_regular(p):raise ValueError('Sauvegarde non autorisée.')
            code=p.read_bytes(); v=source_version(code); digest=hashlib.sha256(code).hexdigest()
        except Exception as e:messagebox.showerror('Restauration',str(e));return
        self.start('Plan de restauration',lambda:('Version actuelle : '+VERSION+'\nVersion à restaurer : '+v+'\nSauvegarde : '+p.name+'\nLes données personnelles seront conservées.','app_rollback',[(str(p),digest)]))
    def execute(self):
        if self.busy or not self.plan:return
        kind,plan=self.kind,self.plan[:]
        if not messagebox.askyesno('Confirmation',f'Autoriser cette action ({kind}) sur {len(plan)} élément(s) ?\nConsultez le plan affiché avant de continuer.',default='no'):return
        if kind in ('app_update','app_rollback') and not messagebox.askyesno('Confirmer le remplacement du logiciel','Seul optimizer.py sera remplacé. Une sauvegarde de la version actuelle sera créée. Le programme se fermera après le remplacement. Continuer ?',default='no'):return
        if kind=='clean_direct' and not messagebox.askyesno('Suppression définitive',f'Supprimer définitivement les {len(plan)} fichiers temporaires affichés ({human(sum(x[1] for x in plan))}) ? Cette action ne passe pas par la corbeille. Fermez vos applications avant de continuer.',default='no'):return
        if kind=='purge' and not messagebox.askyesno('Suppression définitive','Ces fichiers ne pourront plus être restaurés. Confirmez-vous la suppression ?',default='no'):return
        def run():
            if kind=='clean_direct':
                done,freed,skipped=remove_targeted_temp(plan,temp_root())
                return f'{done} fichiers supprimés ; {human(freed)} de taille logique supprimée. {len(skipped)} ignorés.\n'+'\n'.join(skipped),None,[]
            if kind=='game_boost':
                apply_game(plan[0])
                return 'Profil Hautes performances activé et vérifié. Profil précédent sauvegardé. Utilisez Quitter le profil Gaming après votre session.',None,[]
            if kind=='game_restore':
                restore_game(*plan[0])
                return 'Profil précédent restauré et vérifié.',None,[]
            if kind=='app_update':
                release=plan[0]
                if config_repo()!=release['repo']:raise ValueError('Le dépôt a changé depuis la vérification.')
                data=fetch(release['url'],MAX_UPDATE)
                code=unpack_update(data,release)
                backup=replace_source(code)
                return 'Version '+release['tag']+' installée. Sauvegarde : '+str(backup),'restart',[]
            if kind=='app_rollback':
                path,digest=plan[0]; p=Path(path)
                if p.resolve().parent!=BACKUPS.resolve() or not safe_regular(p):raise ValueError('Sauvegarde non autorisée.')
                code=p.read_bytes()
                if hashlib.sha256(code).hexdigest()!=digest:raise ValueError('La sauvegarde a changé.')
                backup=replace_source(code)
                return 'Version '+source_version(code)+' restaurée. Version précédente sauvegardée : '+str(backup),'restart',[]
            if kind=='open_app':
                subprocess.Popen([plan[0]],creationflags=FLAGS); return 'Application ouverte.',None,[]
            if kind=='settings':os.startfile(plan[0]);return 'Paramètres Windows ouverts. Aucune modification automatique.',None,[]
            if kind=='taskmgr':subprocess.Popen(['taskmgr.exe']);return 'Gestionnaire des tâches ouvert.',None,[]
            if kind=='repair':
                rc=ctypes.windll.shell32.ShellExecuteW(None,'runas','cmd.exe','/k DISM.exe /Online /Cleanup-Image /RestoreHealth && sfc.exe /scannow',None,1)
                if rc<=32:raise RuntimeError('Élévation refusée ou lancement impossible.')
                return 'Fenêtre de réparation lancée. Consultez son résultat ; ne fermez pas pendant la réparation.',None,[]
            done=0; errors=[]
            if kind=='purge':
                root=APP/'Quarantaine'; freed=0
                for path,size,mtime in plan:
                    p=Path(path)
                    try:
                        if not safe_regular(p) or not p.resolve().is_relative_to(root.resolve()) or p.stat().st_mtime_ns!=mtime or p.stat().st_size!=size:continue
                        p.unlink(); done+=1; freed+=size
                    except OSError as e:errors.append(str(e))
                return f'{done} fichiers supprimés définitivement. Taille logique : {human(freed)}.\n'+'\n'.join(errors[:20]),None,[]
            if kind=='clean':
                root=Path(os.environ['LOCALAPPDATA'])/'Temp'; quarantine=APP/'Quarantaine'/datetime.now().strftime('%Y%m%d-%H%M%S-%f'); quarantine.mkdir(parents=True)
                manifest=quarantine/'manifest.jsonl'
                for path,size,mtime in plan:
                    p=Path(path)
                    try:
                        if not safe_regular(p) or not p.resolve().is_relative_to(root.resolve()) or p.stat().st_mtime_ns!=mtime or p.stat().st_size!=size:continue
                        dest=quarantine/f'{done:06d}_{p.name}'; shutil.move(str(p),str(dest)); done+=1
                        with manifest.open('a',encoding='utf-8') as f:f.write(json.dumps({'source':str(p),'destination':str(dest)},ensure_ascii=False)+'\n')
                    except OSError as e:errors.append(str(e))
                return f'{done} fichiers déplacés en quarantaine : {quarantine}\nEspace disque non libéré tant que la quarantaine est conservée. Restauration manuelle via manifest.jsonl.\n'+'\n'.join(errors[:20]),None,[]
            if kind=='desktop':
                root=known_folder('DesktopDirectory'); target=root/('Bureau_Trie_'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')); target.mkdir(); manifest=target/'manifest.jsonl'
                for path,g,mtime,size in plan:
                    p=Path(path)
                    try:
                        if p.parent!=root or not safe_regular(p) or p.stat().st_mtime_ns!=mtime or p.stat().st_size!=size:continue
                        dest=target/g/p.name; dest.parent.mkdir(exist_ok=True)
                        if dest.exists():continue
                        shutil.move(str(p),str(dest)); done+=1
                        with manifest.open('a',encoding='utf-8') as f:f.write(json.dumps({'source':str(p),'destination':str(dest)},ensure_ascii=False)+'\n')
                    except OSError as e:errors.append(str(e))
                return f'{done} fichiers rangés dans {target}.\nRestauration manuelle possible via manifest.jsonl.\n'+'\n'.join(errors[:20]),None,[]
            return 'Action inconnue.',None,[]
        self.start('Exécution autorisée',run)


    def preferences(self):
        if self.busy:return
        old=read_preferences()
        model=simpledialog.askstring('Préférences locales','Nom exact du modèle Ollama installé (ex. qwen2.5:3b).',initialvalue=old.get('model','qwen2.5:3b'),parent=self.root)
        if model is None:return
        if not re.fullmatch(r'[A-Za-z0-9._:/-]{1,120}',model):messagebox.showerror('Modèle','Nom invalide');return
        notes=simpledialog.askstring('Préférences locales','Préférences non sensibles : style, objectifs, matériel. Elles seront envoyées uniquement au modèle local lors des demandes IA.',initialvalue=old.get('notes',''),parent=self.root)
        if notes is None:return
        if messagebox.askyesno('Enregistrer','Enregistrer ces préférences locales ? Vous pouvez les effacer en laissant le champ vide.',default='no'):
            atomic_write(APP/'preferences.json',json.dumps({'model':model,'notes':notes[:2000]},ensure_ascii=False).encode('utf-8'))
    def ai(self):
        if self.busy:return
        prompt=simpledialog.askstring('Assistant IA local','Votre question en français (conseils seulement ; aucune commande système exécutée).',initialvalue=self.entry.get(),parent=self.root)
        if not prompt:return
        def run():
            answer=local_chat(prompt)
            return 'Réponse IA locale (à vérifier) :\n'+answer+'\n\nPour agir, choisissez un outil dans le menu. Aucun ordre de l’IA n’est exécuté.',None,[]
        self.start('Consultation du modèle local',run)
    def ai_route(self):
        if self.busy:return
        prompt=simpledialog.askstring('Proposer un outil','Que souhaitez-vous faire ? L’IA choisit un outil autorisé, vous confirmez ensuite.',initialvalue=self.entry.get(),parent=self.root)
        if not prompt:return
        allowed={'diagnostic','nettoyage','demarrage','performance','gaming','temperatures','bureau','updates'}
        def run():
            answer=local_chat('Réponds uniquement par un seul mot exact parmi : diagnostic, nettoyage, demarrage, performance, gaming, temperatures, bureau, updates. Si aucun ne convient, réponds aucun. Demande : '+prompt).strip().lower()
            if answer not in allowed:return 'Aucun outil valide proposé. Utilisez le menu.',None,[]
            return 'Outil proposé : '+answer,'ai_route',[answer]
        self.start('Proposition IA',run)
    def voice(self):
        if self.busy:return
        if not messagebox.askyesno('Microphone','Activer le microphone pour une seule dictée ? Le texte sera placé dans la barre de commandes, sans exécution automatique.',default='no'):return
        def run():
            result=powershell("Add-Type -AssemblyName System.Speech; $r=New-Object System.Speech.Recognition.SpeechRecognitionEngine ([System.Globalization.CultureInfo]::GetCultureInfo('fr-FR')); try { $r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); $r.SetInputToDefaultAudioDevice(); $x=$r.Recognize([TimeSpan]::FromSeconds(6)); if ($x) {$x.Text} } finally {$r.Dispose()}")
            return (result,'voice_text',[]) if result else ('Aucune parole reconnue.',None,[])
        self.start('Dictée ponctuelle',run)
    def screen(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.root,title='Choisir une capture que vous avez vérifiée',filetypes=[('Images PNG/JPEG','*.png *.jpg *.jpeg')])
        if not path:return
        p=Path(path)
        if not safe_regular(p) or p.stat().st_size>8*1024*1024:messagebox.showerror('Capture','Image ordinaire de 8 Mio maximum requise.');return
        question=simpledialog.askstring('Analyser une capture','Question sur cette image (un modèle Ollama compatible vision est nécessaire).',initialvalue='Explique ce que tu vois et propose des conseils.',parent=self.root)
        if not question:return
        if not messagebox.askyesno('Confidentialité','Envoyer cette image sélectionnée au modèle Ollama sur cet ordinateur ? Vérifiez qu’elle ne contient aucune donnée sensible.',default='no'):return
        self.start('Analyse locale de capture',lambda:('Réponse IA (à vérifier) :\n'+local_chat(question,p.read_bytes()),None,[]))
    def open_app(self):
        if self.busy:return
        name=simpledialog.askstring('Ouvrir une application','Choisir : bloc-notes, calculatrice, explorateur, gestionnaire des tâches.',parent=self.root)
        allowed={'bloc-notes':'notepad.exe','calculatrice':'calc.exe','explorateur':'explorer.exe','gestionnaire des tâches':'taskmgr.exe'}
        if not name:return
        exe=allowed.get(name.strip().lower())
        if not exe:messagebox.showinfo('Non autorisé','Application hors liste autorisée.');return
        path=str(Path(os.environ.get('SystemRoot',r'C:\Windows'))/exe) if exe=='explorer.exe' else str(Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/exe)
        self.start('Plan ouverture',lambda:('Ouvrir '+name+' ? Aucun autre ordre ne sera exécuté.','open_app',[path]))
    def game_profile(self):
        if self.busy:return
        def run():
            active=subprocess.check_output(['powercfg.exe','/getactivescheme'],creationflags=FLAGS,encoding='utf-8',errors='replace',timeout=20)
            listing=subprocess.check_output(['powercfg.exe','/list'],creationflags=FLAGS,encoding='utf-8',errors='replace',timeout=20)
            return active+'\n'+listing+'\nChoisissez un profil dans les paramètres Windows. Pas de modification des services, pilotes ou fréquences.','settings',['ms-settings:powersleep']
        self.start('Profil Gaming : alimentation et diagnostic',run)
    def live(self):
        if self.busy:return
        if getattr(self,'monitor_window',None) is not None and self.monitor_window.winfo_exists():self.monitor_window.lift();return
        win=tk.Toplevel(self.root); self.monitor_window=win; win.title('Monitoring local — fermeture pour arrêter'); win.geometry('660x440'); win.configure(bg='#101827')
        info=tk.StringVar(value='Collecte…'); tk.Label(win,textvariable=info,bg='#101827',fg='#e6eefb',font=('Segoe UI',12)).pack(pady=12)
        canvas=tk.Canvas(win,bg='#1b283a',height=280,highlightthickness=0);canvas.pack(fill='both',expand=True,padx=12,pady=8)
        tk.Label(win,text='Bleu : CPU | Vert : RAM | Orange : GPU (si disponible)',bg='#101827',fg='#d9e8fc').pack(pady=8)
        q=queue.Queue(); stop=threading.Event(); history=[]
        def worker():
            prev=None
            while not stop.is_set():
                try:
                    current=system_ticks(); cpu=None
                    if prev:
                        total=current[1]+current[2]-prev[1]-prev[2]
                        if total>0:cpu=max(0,min(100,100*(1-(current[0]-prev[0])/total)))
                    prev=current; ram=ram_load(); gpu,temp=gpu_load(); q.put((cpu,ram,gpu,temp))
                except Exception as e:q.put(str(e))
                stop.wait(3)
        def draw():
            if stop.is_set():return
            try:
                while True:
                    result=q.get_nowait()
                    if isinstance(result,str):info.set(result);continue
                    cpu,ram,gpu,temp=result; history.append(result); del history[:-40]
                    fmt=lambda x:'—' if x is None else f'{x:.0f} %'
                    info.set(f'CPU {fmt(cpu)}   RAM {fmt(ram)}   GPU {fmt(gpu)}   GPU {temp if temp is not None else "—"} °C')
                    canvas.delete('all'); w=max(100,canvas.winfo_width()); h=max(100,canvas.winfo_height()); left=35
                    for y in (0,25,50,75,100):
                        yy=10+(100-y)*(h-25)/100; canvas.create_line(left,yy,w-8,yy,fill='#435166'); canvas.create_text(17,yy,text=str(y),fill='#b8c8dd')
                    for i,color in enumerate(('#69baff','#61d9aa','#ffad69')):
                        last=None
                        for j,row in enumerate(history):
                            v=row[i]; pt=None if v is None else (left+j*(w-left-8)/39,10+(100-v)*(h-25)/100)
                            if last and pt:canvas.create_line(*last,*pt,fill=color,width=2)
                            last=pt
            except queue.Empty:pass
            win.after(300,draw)
        def close():stop.set(); win.destroy()
        win.protocol('WM_DELETE_WINDOW',close); threading.Thread(target=worker,daemon=True).start(); draw()

if __name__=='__main__':
    if sys.platform!='win32':sys.exit('Application réservée à Windows.')
    App(tk.Tk()).root.mainloop()
