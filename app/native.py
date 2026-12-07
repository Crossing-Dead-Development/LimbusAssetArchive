
"""Native Win32 frontend. No HTTP, browser or WebView."""
import ctypes as C, os, sys, math, json, threading, traceback, shutil
from ctypes import wintypes as W
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from queue import Queue, Empty
from pathlib import Path

# Keep one application instance per Windows session, including Debug-Start.
# The kernel releases the handle automatically when the process exits.
def claim_instance():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    user = C.WinDLL('user32', use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
    create.restype = C.c_void_p
    close = kernel.CloseHandle
    close.argtypes = [C.c_void_p]
    close.restype = W.BOOL
    box = user.MessageBoxW
    box.argtypes = [C.c_void_p, W.LPCWSTR, W.LPCWSTR, W.UINT]
    box.restype = C.c_int
    C.set_last_error(0)
    handle = create(None, False, r'Local\CrossingDead.LimbusAssetArchive.SingleInstance')
    error = C.get_last_error()
    if not handle:
        box(None, '無法取得單一執行個體鎖 / Cannot acquire single-instance lock: ' + str(error),
            'Limbus Asset Archive', 0x10)
        raise SystemExit(1)
    if error == 183:  # ERROR_ALREADY_EXISTS
        close(handle)
        find = user.FindWindowW
        find.argtypes = [W.LPCWSTR, W.LPCWSTR]
        find.restype = C.c_void_p
        existing = find('LaaDesktop', None)
        if existing:
            iconic = user.IsIconic
            iconic.argtypes = [C.c_void_p]; iconic.restype = W.BOOL
            show = user.ShowWindow
            show.argtypes = [C.c_void_p, C.c_int]; show.restype = W.BOOL
            foreground = user.SetForegroundWindow
            foreground.argtypes = [C.c_void_p]; foreground.restype = W.BOOL
            if iconic(existing): show(existing, 9)
            if not foreground(existing):
                flash = user.FlashWindow
                flash.argtypes = [C.c_void_p, W.BOOL]; flash.restype = W.BOOL
                flash(existing, True)
        else:
            box(None, '程式已啟動或正在結束，請勿重複開啟。\n'
                'The application is already starting or closing.',
                'Limbus Asset Archive', 0x40)
        raise SystemExit(0)
    return handle

_INSTANCE_HANDLE = claim_instance()

# Early startup diagnostics; must run before native DLL imports.
import os, sys, traceback, time, faulthandler
from pathlib import Path
_LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "CrossingDead" / "LimbusAssetArchive"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
_STARTUP_LOG = _LOG_DIR / "startup.log"
_DIAG = _STARTUP_LOG.open("w", encoding="utf-8", buffering=1)
if sys.stdout is None: sys.stdout = _DIAG
if sys.stderr is None: sys.stderr = _DIAG
def trace(s):
    line = time.strftime("%H:%M:%S") + " " + str(s)
    print(line, file=_DIAG, flush=True)
    if sys.stdout is not _DIAG: print(line, flush=True)
def startup_error(exc_type, exc, tb):
    detail = "".join(traceback.format_exception(exc_type, exc, tb))
    trace(detail)
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, detail + "\\nLog: " + str(_STARTUP_LOG), "Limbus Asset Archive startup error", 0x10)
    except Exception:
        pass
sys.excepthook = startup_error
faulthandler.enable(file=_DIAG)
faulthandler.dump_traceback_later(15, repeat=True, file=_DIAG)
trace("Python " + sys.version + " | " + sys.executable)

import archive_core as A
trace("archive_core imported")
u=C.WinDLL('user32',use_last_error=True); k=C.WinDLL('kernel32'); g=C.WinDLL('gdi32'); gp=C.WinDLL('gdiplus'); mm=C.WinDLL('winmm'); sh=C.WinDLL('shell32'); ole=C.WinDLL('ole32')
P=C.c_void_p; L=C.c_ssize_t; U=C.c_size_t
cc=C.WinDLL('comctl32')
trace('Windows DLLs loaded')
def api(d,n,r,args):
    f=getattr(d,n); f.restype=r; f.argtypes=args; return f
CW=api(u,'CreateWindowExW',P,[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,P,P,P,P])
SM=api(u,'SendMessageW',L,[P,W.UINT,U,L])
DW=api(u,'DefWindowProcW',L,[P,W.UINT,U,L])
api(u,'SetWindowTextW',W.BOOL,[P,W.LPCWSTR]);api(u,'GetWindowTextW',C.c_int,[P,W.LPWSTR,C.c_int]);api(u,'GetWindowTextLengthW',C.c_int,[P])
api(u,'ShowWindow',W.BOOL,[P,C.c_int]);api(u,'MoveWindow',W.BOOL,[P,C.c_int,C.c_int,C.c_int,C.c_int,W.BOOL]);api(u,'EnableWindow',W.BOOL,[P,W.BOOL])
api(u,'InvalidateRect',W.BOOL,[P,P,W.BOOL]);api(u,'GetClientRect',W.BOOL,[P,C.POINTER(W.RECT)]);api(u,'DestroyWindow',W.BOOL,[P])
api(u,'MessageBoxW',C.c_int,[P,W.LPCWSTR,W.LPCWSTR,W.UINT]);api(u,'SetTimer',U,[P,U,W.UINT,P]);api(u,'KillTimer',W.BOOL,[P,U])
api(u,'LoadImageW',P,[P,W.LPCWSTR,W.UINT,C.c_int,C.c_int,W.UINT]);api(u,'LoadCursorW',P,[P,P]);api(k,'GetModuleHandleW',P,[W.LPCWSTR])
api(g,'GetStockObject',P,[C.c_int]);api(g,'CreateSolidBrush',P,[W.DWORD]);api(g,'DeleteObject',W.BOOL,[P]);api(u,'FillRect',C.c_int,[P,C.POINTER(W.RECT),P])
api(mm,'mciSendStringW',W.DWORD,[W.LPCWSTR,W.LPWSTR,W.UINT,P]);api(mm,'mciGetErrorStringW',W.BOOL,[W.DWORD,W.LPWSTR,W.UINT])
api(ole,'CoInitialize',L,[P]);api(ole,'CoTaskMemFree',None,[P])
api(sh,'SHGetPathFromIDListW',W.BOOL,[P,W.LPWSTR])
if hasattr(sh,'SHGetPathFromIDListEx'):
    api(sh,'SHGetPathFromIDListEx',W.BOOL,[P,W.LPWSTR,W.DWORD,W.DWORD])
CB=C.WINFUNCTYPE(L,P,W.UINT,U,L)
class WC(C.Structure):
    _fields_=[('style',W.UINT),('proc',CB),('cls',C.c_int),('wnd',C.c_int),('inst',P),('icon',P),('cursor',P),('brush',P),('menu',W.LPCWSTR),('name',W.LPCWSTR)]
class PS(C.Structure):
    _fields_=[('hdc',P),('erase',W.BOOL),('rect',W.RECT),('restore',W.BOOL),('inc',W.BOOL),('reserved',C.c_byte*32)]
class BI(C.Structure):
    _fields_=[('owner',P),('root',P),('display',W.LPWSTR),('title',W.LPCWSTR),('flags',W.UINT),('callback',P),('param',L),('image',C.c_int)]
class GSI(C.Structure):
    _fields_=[('version',W.UINT),('debug',P),('bg',W.BOOL),('codecs',W.BOOL)]
api(u,'RegisterClassW',W.ATOM,[C.POINTER(WC)])
api(u,'BeginPaint',P,[P,C.POINTER(PS)]);api(u,'EndPaint',W.BOOL,[P,C.POINTER(PS)])
api(u,'GetMessageW',C.c_int,[C.POINTER(W.MSG),P,W.UINT,W.UINT]);api(u,'TranslateMessage',W.BOOL,[C.POINTER(W.MSG)]);api(u,'DispatchMessageW',L,[C.POINTER(W.MSG)])
api(sh,'SHBrowseForFolderW',P,[C.POINTER(BI)])
api(gp,'GdiplusStartup',C.c_int,[C.POINTER(U),C.POINTER(GSI),P]);api(gp,'GdiplusShutdown',None,[U])
for n,args in [('GdipCreateFromHDC',[P,C.POINTER(P)]),('GdipLoadImageFromFile',[W.LPCWSTR,C.POINTER(P)]),('GdipGetImageWidth',[P,C.POINTER(W.UINT)]),('GdipGetImageHeight',[P,C.POINTER(W.UINT)]),('GdipDrawImageRectI',[P,P,C.c_int,C.c_int,C.c_int,C.c_int]),('GdipDeleteGraphics',[P]),('GdipDisposeImage',[P]),('GdipSetInterpolationMode',[P,C.c_int])]:api(gp,n,C.c_int,args)
class LVITEM(C.Structure):
    _fields_=[('mask',W.UINT),('iItem',C.c_int),('iSubItem',C.c_int),('state',W.UINT),('stateMask',W.UINT),('pszText',W.LPWSTR),('cchTextMax',C.c_int),('iImage',C.c_int),('lParam',L),('iIndent',C.c_int),('iGroupId',C.c_int),('cColumns',W.UINT),('puColumns',P),('piColFmt',P),('iGroup',C.c_int)]
class NMHDR(C.Structure):
    _fields_=[('hwndFrom',P),('idFrom',U),('code',W.UINT)]
class NMLISTVIEW(C.Structure):
    _fields_=[('hdr',NMHDR),('iItem',C.c_int),('iSubItem',C.c_int),('uNewState',W.UINT),('uOldState',W.UINT),('uChanged',W.UINT),('ptAction',W.POINT),('lParam',L)]
api(cc,'ImageList_Create',P,[C.c_int,C.c_int,W.UINT,C.c_int,C.c_int])
api(cc,'ImageList_Add',C.c_int,[P,P,P]);api(cc,'ImageList_Destroy',W.BOOL,[P])
api(gp,'GdipCreateBitmapFromScan0',C.c_int,[C.c_int,C.c_int,C.c_int,C.c_int,P,C.POINTER(P)])
api(gp,'GdipGetImageGraphicsContext',C.c_int,[P,C.POINTER(P)])
api(gp,'GdipGraphicsClear',C.c_int,[P,W.DWORD])
api(gp,'GdipCreateHBITMAPFromBitmap',C.c_int,[P,C.POINTER(P),W.DWORD])
api(gp,'GdipCreateSolidFill',C.c_int,[W.DWORD,C.POINTER(P)])
api(gp,'GdipDeleteBrush',C.c_int,[P])
api(gp,'GdipFillRectangleI',C.c_int,[P,P,C.c_int,C.c_int,C.c_int,C.c_int])
api(gp,'GdipFillPolygonI',C.c_int,[P,P,C.POINTER(W.POINT),C.c_int,C.c_int])
class ICC(C.Structure):
    _fields_=[('dwSize',W.DWORD),('dwICC',W.DWORD)]
api(cc,'InitCommonControlsEx',W.BOOL,[C.POINTER(ICC)])
if not cc.InitCommonControlsEx(C.byref(ICC(C.sizeof(ICC),1))): raise C.WinError(C.get_last_error())
trace('Common controls initialized')
FONT=g.GetStockObject(17); INST=k.GetModuleHandleW(None)
CWD=0x40000000; VIS=0x10000000; TAB=0x10000; BORDER=0x800000
hw=None; canvas=None; controls={}; positions={}; groups={}; labels={}; items=[]; selected=None; page=1; total=0; root=None; lang='zh'; mode='extract'; image=P(); playing=False; last_log=None; progress_view={}; last_progress_ui=None; thumbs=None; refreshing=False; ready=False

# Crossing Dead / Limbus-inspired native theme. COLORREF is BGR.
def rgb(h):
    h=h.lstrip('#');return int(h[0:2],16)|(int(h[2:4],16)<<8)|(int(h[4:6],16)<<16)
BG=rgb('100b08'); SIDE=rgb('17100c'); PANEL=rgb('20150e'); INPUT=rgb('120c08')
LINE=rgb('76502b'); GOLD=rgb('e8b84f'); LIGHT=rgb('f3e2bd'); MUTED=rgb('ba9d7a')
BUTTON=rgb('322013'); ACTIVE=rgb('50351b'); DISABLED=rgb('292019')
CHECKS=set(range(20,27))|{52,55}; checkstate={}; buttonids=set(); brushcache={}
logo=P(); fonts={}; sectionrects=[]; client=(1144,741)
def brush(color):
    if color not in brushcache:brushcache[color]=g.CreateSolidBrush(color)
    return brushcache[color]
def rect(dc,r,color):
    rr=W.RECT(*r) if isinstance(r,tuple) else r
    u.FillRect(dc,C.byref(rr),brush(color))
def frame(dc,r,color=LINE):
    rr=W.RECT(*r) if isinstance(r,tuple) else r
    u.FrameRect(dc,C.byref(rr),brush(color))
def font(size,weight=400):
    key=(size,weight)
    if key not in fonts:
        fonts[key]=g.CreateFontW(-size,0,0,0,weight,0,0,0,1,0,0,5,0,'Microsoft JhengHei UI')
    return fonts[key] or FONT
def drawtext(dc,content,r,color=LIGHT,size=15,weight=400,flags=0x24):
    old=g.SelectObject(dc,font(size,weight));g.SetBkMode(dc,1);g.SetTextColor(dc,color)
    rr=W.RECT(*r) if isinstance(r,tuple) else r
    u.DrawTextW(dc,str(content),-1,C.byref(rr),flags|0x800)
    g.SelectObject(dc,old)
class DRAWITEM(C.Structure):
    _fields_=[('CtlType',W.UINT),('CtlID',W.UINT),('itemID',W.UINT),('itemAction',W.UINT),('itemState',W.UINT),('hwndItem',P),('hDC',P),('rcItem',W.RECT),('itemData',U)]
class MINMAX(C.Structure):
    _fields_=[('reserved',W.POINT),('maxSize',W.POINT),('maxPosition',W.POINT),('minTrackSize',W.POINT),('maxTrackSize',W.POINT)]
api(u,'FrameRect',C.c_int,[P,C.POINTER(W.RECT),P])
api(u,'DrawTextW',C.c_int,[P,W.LPCWSTR,C.c_int,C.POINTER(W.RECT),W.UINT])
api(u,'GetDlgCtrlID',C.c_int,[P]);api(u,'IsWindowEnabled',W.BOOL,[P])
api(g,'SetTextColor',W.DWORD,[P,W.DWORD]);api(g,'SetBkColor',W.DWORD,[P,W.DWORD])
api(g,'SetBkMode',C.c_int,[P,C.c_int]);api(g,'SelectObject',P,[P,P])
api(g,'CreateFontW',P,[C.c_int]*5+[W.DWORD]*8+[W.LPCWSTR])
api(u,'PostQuitMessage',None,[C.c_int]);api(u,'GetFocus',P,[])
try:
    ux=C.WinDLL('uxtheme');api(ux,'SetWindowTheme',L,[P,W.LPCWSTR,W.LPCWSTR])
except OSError:ux=None
def redraw_buttons():
    for i in buttonids:
        if i in controls:u.InvalidateRect(controls[i],None,True)
def draw_button(di):
    i=di.CtlID;dc=di.hDC;r=di.rcItem
    disabled=bool(di.itemState&4);pressed=bool(di.itemState&1)
    nav=i in (1,2,5); active=nav and mode=={1:'extract',2:'preview',5:'about'}[i]
    color=DISABLED if disabled else GOLD if i==28 and not pressed else ACTIVE if active or pressed else BUTTON
    fg=MUTED if disabled else BG if i==28 and not pressed else LIGHT
    rect(dc,r,color);frame(dc,r,GOLD if active or pressed or i==28 else LINE)
    if i in CHECKS:
        # A native owner-drawn push button retains keyboard activation; check state lives here.
        rr=(r.left+10,r.top+(r.bottom-r.top-16)//2,r.left+26,r.top+(r.bottom-r.top-16)//2+16)
        rect(dc,rr,INPUT);frame(dc,rr,GOLD if checked(i) else MUTED)
        if checked(i):rect(dc,(rr[0]+4,rr[1]+4,rr[2]-4,rr[3]-4),GOLD)
        drawtext(dc,text(i),(r.left+36,r.top,r.right-4,r.bottom),fg,14,400)
    else:
        if active:rect(dc,(r.left+1,r.top+1,r.left+4,r.bottom-1),GOLD)
        drawtext(dc,text(i),(r.left+5,r.top,r.right-5,r.bottom),fg,15,700 if active or i==28 else 400,0x25)
    # Keyboard focus stays visible as a solid outer gold border, never a dotted rectangle.
    if di.itemState&0x10 and not disabled:
        frame(dc,r,GOLD if i!=28 else LIGHT)
def layout():
    global client,sectionrects
    r=W.RECT();u.GetClientRect(hw,C.byref(r));w,h=max(r.right,900),max(r.bottom,610);client=(w,h)
    x=202; right=w-18; ww=right-x; foot=h-43
    def mv(i,a,b,c,d):
        positions[i]=(a,b,c,d);u.MoveWindow(controls[i],a,b,max(1,c),max(1,d),True)
    for i,y in [(1,117),(2,162),(5,207)]:mv(i,14,y,160,38)
    mv(3,w-143,25,125,34)
    # Shared output field, kept visible only in extract/preview.
    ly=224 if mode=='extract' else 175
    mv(43,x+16,ly+4,150,25);mv(15,x+170,ly,ww-270,30);mv(16,right-91,ly,75,30)
    if mode=='extract':
        sectionrects=[(x,105,right,307),(x,319,right,432),(x,444,right,foot-10)]
        for i,j,k,y in [(10,11,12,144),(42,13,14,184)]:
            mv(i,x+16,y+4,150,25);mv(j,x+170,y,ww-270,30);mv(k,right-91,y,75,30)
        mv(44,x+16,268,150,24);mv(17,x+170,264,220,30);mv(55,x+405,264,ww-421,30)
        gap=8; cw=(ww-32-3*gap)//4
        for idx,i in enumerate([*range(20,27),52]):mv(i,x+16+(idx%4)*(cw+gap),353+(idx//4)*36,cw,30)
        mv(28,x+16,477,176,34);mv(29,x+200,477,110,34);mv(56,x+320,477,180,34);mv(57,x+510,477,150,34)
        mv(62,x+16,517,ww-32,25)
        mv(63,x+16,545,ww-32,19)
        mv(64,x+16,568,ww-32,38)
        mv(27,x+16,610,ww-32,max(25,foot-626))
    elif mode=='preview':
        sectionrects=[(x,105,right,254),(x,266,right,foot-10)]
        mv(46,x+16,144,68,25);mv(31,x+84,140,ww-390,30)
        mv(32,right-298,140,124,180);mv(30,right-165,140,149,30)
        mv(59,x+16,215,150,25);mv(58,x+170,211,ww-186,360)
        mv(33,x+16,300,96,30);mv(34,x+119,300,96,30);mv(40,x+226,304,max(100,ww-420),24)
        mv(53,right-184,300,68,30);mv(54,right-110,300,94,30)
        lw=int((ww-44)*.48); px=x+16+lw+12; pw=right-16-px
        by=342; bottom=foot-24; bh=bottom-by
        mv(35,x+16,by,lw,bh)
        ph=max(85,int((bh-48)*.67))
        mv(50,px,by,pw,ph);mv(36,px,by+ph+8,pw,max(45,bh-ph-52))
        bw=(pw-12)//3
        for j,i in enumerate((37,38,39)):mv(i,px+j*(bw+6),bottom-34,bw,34)
    else:
        sectionrects=[(x,105,right,foot-10)]
        mv(60,x+16,410,190,34);mv(61,x+220,410,190,34)
    mv(41,x+12,foot+4,ww-24,25)
    u.InvalidateRect(hw,None,True)
def draw_shell(h):
    ps=PS();dc=u.BeginPaint(h,C.byref(ps))
    try:
        r=W.RECT();u.GetClientRect(h,C.byref(r));w=r.right;ht=r.bottom
        rect(dc,r,BG);rect(dc,(0,0,w,86),SIDE);rect(dc,(0,86,188,ht),SIDE)
        rect(dc,(0,84,w,86),GOLD);rect(dc,(187,86,188,ht),LINE)
        if logo.value:
            gr=P()
            if not gp.GdipCreateFromHDC(dc,C.byref(gr)):
                gp.GdipSetInterpolationMode(gr,7);gp.GdipDrawImageRectI(gr,logo,14,7,70,70);gp.GdipDeleteGraphics(gr)
        drawtext(dc,'LIMBUS ASSET ARCHIVE',(94,10,w-155,42),GOLD,25,700)
        drawtext(dc,'跨越死亡  /  CROSSING DEAD   •   v0.3.7',(96,45,w-155,69),MUTED,13)
        drawtext(dc,tr('工作區','WORKSPACE'),(16,91,174,114),MUTED,12,700)
        drawtext(dc,tr('本機素材庫','LOCAL ARCHIVE'),(16,ht-99,174,ht-74),GOLD,13,700)
        drawtext(dc,'UNITY  6000.3',(16,ht-70,174,ht-48),MUTED,12)
        drawtext(dc,tr('非官方工具','UNOFFICIAL TOOL'),(16,ht-45,174,ht-20),MUTED,12)
        for rr in sectionrects:rect(dc,rr,PANEL);frame(dc,rr,LINE)
        x=218; end=w-32
        def heading(y,zh,en):drawtext(dc,tr(zh,en),(x,y,end,y+25),GOLD,16,700)
        if mode=='extract':
            heading(111,'01  資料來源與輸出','01  SOURCE & DESTINATION')
            heading(325,'02  提取選項','02  EXTRACTION OPTIONS')
            heading(450,'03  執行與日誌','03  RUN & LOG')
        elif mode=='preview':
            heading(111,'01  搜尋與素材庫','01  SEARCH & LIBRARY')
            heading(271,'02  素材預覽  /  每頁 100 個','02  ASSET PREVIEW  /  100 PER PAGE')
        else:
            heading(116,'關於此工具','ABOUT THIS TOOL')
            drawtext(dc,'Limbus Asset Archive  /  v0.3.7',(x,160,end,196),LIGHT,23,700)
            drawtext(dc,'跨越死亡 · Crossing Dead',(x,205,end,235),GOLD,18,700)
            lines=[tr('本機 Unity 資源解包與預覽工具。','Local Unity extraction and media preview tool.'),
                   tr('圖片 PNG、音訊及影片；原生桌面介面。','PNG, audio and video; native desktop interface.'),
                   tr('此工具並非 Project Moon 官方產品，Logo 及遊戲素材權利歸原權利人。','Unofficial tool. Logo and game assets belong to their respective owners.'),
                   tr('解包後端：AssetStudioMod CLI、vgmstream。','Extraction backends: AssetStudioMod CLI and vgmstream.')]
            for j,line in enumerate(lines):drawtext(dc,line,(x,255+36*j,end,285+36*j),LIGHT,14,400,0x10)
        if mode!='about':
            for i in (11,13,15,17,27,31,32,35,36,50,53):
                if i in positions and groups[i] in ('all',mode) and i!=32:
                    a,b,c,d=positions[i];frame(dc,(a-1,b-1,a+c+1,b+d+1),LINE)
        rect(dc,(188,ht-43,w,ht),SIDE);rect(dc,(188,ht-43,w,ht-42),LINE)
    finally:u.EndPaint(h,C.byref(ps))

def tr(zh,en):return zh if lang=='zh' else en
def populate_filter(index=0):
    combo=controls[32]
    SM(combo,0x14b,0,0)  # CB_RESETCONTENT
    for label in [tr('全部','All'),tr('圖片','Images'),tr('音訊','Audio'),tr('影片','Video')]:
        # SendMessageW reads the UTF-16 buffer synchronously; keep it alive until return.
        buf=C.create_unicode_buffer(label)
        result=SM(combo,0x143,0,C.addressof(buf))  # CB_ADDSTRING
        if result<0:raise RuntimeError('Could not insert filter option: '+label)
    SM(combo,0x14e,max(0,min(3,index)),0)  # CB_SETCURSEL
category_values=['']
def populate_categories(values=None,keep=''):
    global category_values
    vals=['']+list(values if values is not None else category_values[1:])
    if vals==category_values and SM(controls[58],0x147,0,0)>=0 and values is not None:return
    category_values=vals
    combo=controls[58];SM(combo,0x14b,0,0)
    for label in [tr('全部分類','All categories')]+vals[1:]:
        buf=C.create_unicode_buffer(label)
        SM(combo,0x143,0,C.addressof(buf))
    SM(combo,0x14e,vals.index(keep) if keep in vals else 0,0)
def chosen_category():
    i=SM(controls[58],0x147,0,0)
    return category_values[i] if 0<=i<len(category_values) else ''
def text(id): 
    h=controls[id]; b=C.create_unicode_buffer(u.GetWindowTextLengthW(h)+1);u.GetWindowTextW(h,b,len(b));return b.value
def put(id,s):u.SetWindowTextW(controls[id],str(s))
def checked(id):return checkstate.get(id,False)
def check(id,val):
    checkstate[id]=bool(val)
    if id in controls:u.InvalidateRect(controls[id],None,True)
def msg(s):u.MessageBoxW(hw,str(s),'Limbus Asset Archive',0x30)
def ctrl(id,cls,zh,en,x,y,w,h,style=0,group='all',ex=0):
    trace(f'Creating control {id}: {cls}')
    if cls=='BUTTON':
        style=(style&~0xf)|0xb;buttonids.add(id)
    a=CW(ex,cls,tr(zh,en),CWD|VIS|style,x,y,w,h,hw,P(id),INST,None)
    if not a:raise C.WinError(C.get_last_error())
    controls[id]=a;positions[id]=(x,y,w,h);groups[id]=group;labels[id]=(zh,en);SM(a,0x30,font(15),1)
    if ux and cls in ('EDIT','COMBOBOX','SysListView32'):
        ux.SetWindowTheme(a,'DarkMode_Explorer',None)
    trace(f'Control {id} created')
    return a
def choose_folder(title):
    # BROWSEINFOW.pszDisplayName is a writable MAX_PATH wchar buffer.
    # A ctypes c_wchar array cannot be passed directly into an LPWSTR
    # structure field. Cast explicitly and retain the buffer until return.
    display=C.create_unicode_buffer(260)
    path=C.create_unicode_buffer(32768)
    bi=BI(hw,None,C.cast(display,W.LPWSTR),title,0x41,None,0,0)
    pidl=sh.SHBrowseForFolderW(C.byref(bi))
    if not pidl:
        return None
    try:
        # SHGetPathFromIDListEx accepts a caller-specified buffer length.
        # Fall back to the legacy API if the export is not available.
        get_path_ex=getattr(sh,'SHGetPathFromIDListEx',None)
        if get_path_ex is not None:
            ok=get_path_ex(pidl,path,len(path),0)
        else:
            ok=sh.SHGetPathFromIDListW(pidl,path)
        if not ok:
            raise RuntimeError(tr('無法取得所選資料夾的路徑。','Could not resolve the selected folder path.'))
        return path.value
    finally:
        ole.CoTaskMemFree(pidl)

def folder(id):
    path=choose_folder(tr('選擇資料夾','Choose folder'))
    if path is not None:
        put(id,path)
def stop_media():
    global playing,image
    mm.mciSendStringW('close laa_media',None,0,None);playing=False
    if image.value:gp.GdipDisposeImage(image);image=P()
    if canvas:u.InvalidateRect(canvas,None,True)
def choose():
    global selected,image
    stop_media();idx=SM(controls[35],0x100c,U(-1).value,2)
    selected=items[idx] if 0<=idx<len(items) else None
    if not selected:put(36,'');u.InvalidateRect(canvas,None,True);return
    p=root/selected['path']
    aliases=A.asset_aliases(root,selected['hash'])
    put(36,selected['name']+'\r\n'+selected.get('category','')+'\r\n'+str(p)+'\r\n'+f"{selected['width'] or '-'} × {selected['height'] or '-'} | {selected['bytes']:,} B"+'\r\nSHA-256: '+selected['hash']+'\r\n'+'\r\n'.join(f'{a} | {b}' for a,b in aliases))
    if selected['kind']=='image':
        rc=gp.GdipLoadImageFromFile(str(p),C.byref(image))
        if rc:put(36,text(36)+'\r\n'+tr('無法載入圖片','Could not load image'))
    u.InvalidateRect(canvas,None,True)
def play():
    global playing
    if not selected or selected['kind']=='image':return
    mm.mciSendStringW('close laa_media',None,0,None)
    p=root/selected['path']
    if '"' in str(p):return
    cmd=f'open "{p}" alias laa_media'
    rc=mm.mciSendStringW(cmd,None,0,None)
    if not rc and selected['kind']=='video':
        rc=mm.mciSendStringW(f'window laa_media handle {canvas}',None,0,None)
        if not rc:
            r=W.RECT();u.GetClientRect(canvas,C.byref(r))
            rc=mm.mciSendStringW(f'put laa_media destination at 0 0 {r.right} {r.bottom}',None,0,None)
    if not rc:rc=mm.mciSendStringW('play laa_media',None,0,None)
    if rc:
        b=C.create_unicode_buffer(512);mm.mciGetErrorStringW(rc,b,len(b));mm.mciSendStringW('close laa_media',None,0,None);msg(tr('Windows 媒體解碼器不支援此格式：','Windows media codec could not play this file: ')+b.value)
    else:playing=True
def render_thumb(a,source_root):
    bmp=P();gr=P();im=P();hb=P()
    try:
        if gp.GdipCreateBitmapFromScan0(96,96,0,0x26200a,None,C.byref(bmp)):return None
        if gp.GdipGetImageGraphicsContext(bmp,C.byref(gr)):return None
        gp.GdipGraphicsClear(gr,0xff21160f if a['kind']=='image' else 0xff50351b)
        if a['kind']=='image' and not gp.GdipLoadImageFromFile(str(source_root/a['path']),C.byref(im)):
            iw=W.UINT();ih=W.UINT();gp.GdipGetImageWidth(im,C.byref(iw));gp.GdipGetImageHeight(im,C.byref(ih))
            if iw.value and ih.value:
                f=min(94/iw.value,94/ih.value,1.0);ww=max(1,int(iw.value*f));hh=max(1,int(ih.value*f))
                gp.GdipSetInterpolationMode(gr,7);gp.GdipDrawImageRectI(gr,im,(96-ww)//2,(96-hh)//2,ww,hh)
        if a['kind']!='image':
            ink=P()
            if not gp.GdipCreateSolidFill(0xffe8b84f,C.byref(ink)):
                if a['kind']=='audio':
                    for j,hh in enumerate((19,37,56,42,25)):
                        gp.GdipFillRectangleI(gr,ink,24+11*j,(96-hh)//2,6,hh)
                else:
                    pts=(W.POINT*3)(W.POINT(34,24),W.POINT(34,72),W.POINT(72,48))
                    gp.GdipFillPolygonI(gr,ink,pts,3,0)
                gp.GdipDeleteBrush(ink)
        gp.GdipDeleteGraphics(gr);gr=P()
        if gp.GdipCreateHBITMAPFromBitmap(bmp,C.byref(hb),0xff21160f):return None
        result=hb.value;hb=P();return result
    finally:
        if hb.value:g.DeleteObject(hb)
        if im.value:gp.GdipDisposeImage(im)
        if gr.value:gp.GdipDeleteGraphics(gr)
        if bmp.value:gp.GdipDisposeImage(bmp)
# Background database queries and thumbnail decoding; only UI thread changes controls.
preview_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='preview')
preview_queue=Queue()
preview_generation=0
preview_cache=OrderedDict()
preview_initialized=set()
preview_closed=False

def cache_key(a,p):
    return (str(p),a['hash']) if a['kind']=='image' else ('icon',a['kind'])

def page_status(loading=False):
    put(40,(tr('載入中…','Loading…')+'  ' if loading else '')+f'{page} / {max(1,math.ceil(total/100))} | {total:,} '+tr('個素材','assets'))
    put(53,str(page))
    u.EnableWindow(controls[33],page>1)
    u.EnableWindow(controls[34],page*100<total)

def clear_list():
    global thumbs,refreshing
    refreshing=True;lv=controls[35]
    SM(lv,0xb,0,0)
    try:
        SM(lv,0x1009,0,0)
        new=cc.ImageList_Create(96,96,0x20,100,10)
        SM(lv,0x1003,0,new or 0)
        if thumbs:cc.ImageList_Destroy(thumbs)
        thumbs=new
    finally:
        SM(lv,0xb,1,0);u.InvalidateRect(lv,None,True);refreshing=False

def load_page(gen,p,q,kind,requested,category):
    if gen!=preview_generation or preview_closed:return
    try:
        if not (p/'archive.sqlite3').is_file():
            data={'items':[],'total':0,'page':1,'categories':[]};p=None
        else:
            if p not in preview_initialized:
                with A.connect(p):pass
                preview_initialized.add(p)
            data=A.query_assets(p,q,kind,requested,100,category)
            data['categories']=A.categories(p)
        if gen==preview_generation and not preview_closed:preview_queue.put(('page',gen,p,data))
    except Exception as e:
        if gen==preview_generation and not preview_closed:preview_queue.put(('error',gen,str(e)))

def load_thumbs(gen,p,pending):
    # One decoder at a time: avoids memory spikes from several large PNGs.
    for indices,a,key in pending:
        if gen!=preview_generation or preview_closed:return
        try:hb=render_thumb(a,p)
        except Exception:hb=None
        if hb:
            if gen!=preview_generation or preview_closed:g.DeleteObject(hb);return
            preview_queue.put(('thumb',gen,indices,key,hb))

def apply_page(p,data,gen):
    global root,items,total,page,refreshing
    root=p;items=data['items'];total=data['total'];page=data['page']
    previous=chosen_category();populate_categories(data['categories'],previous)
    if previous and previous not in category_values:
        refresh(True);return
    lv=controls[35];pending={};refreshing=True
    SM(lv,0xb,0,0)
    try:
        for i,a in enumerate(items):
            key=cache_key(a,p);ix=-1
            if key in preview_cache:
                preview_cache.move_to_end(key)
                if thumbs:ix=cc.ImageList_Add(thumbs,preview_cache[key],None)
            else:
                if key not in pending:pending[key]=([],a,key)
                pending[key][0].append(i)
            lab=f"[{a['kind']}] {a['name']}"
            it=LVITEM();it.mask=3;it.iItem=i;it.pszText=lab;it.iImage=ix
            SM(lv,0x104d,0,C.addressof(it))
    finally:
        SM(lv,0xb,1,0);u.InvalidateRect(lv,None,True);refreshing=False
    page_status()
    if pending:preview_pool.submit(load_thumbs,gen,p,list(pending.values()))

def pump_preview():
    for _ in range(16):
        try:event=preview_queue.get_nowait()
        except Empty:break
        tag,gen,*payload=event
        if gen!=preview_generation or preview_closed:
            if tag=='thumb':g.DeleteObject(payload[-1])
            continue
        if tag=='page':apply_page(*payload,gen)
        elif tag=='error':
            page_status();msg(payload[0])
        elif tag=='thumb':
            indices,key,hb=payload
            if key in preview_cache:
                g.DeleteObject(hb);hb=preview_cache[key]
            else:preview_cache[key]=hb
            preview_cache.move_to_end(key)
            while len(preview_cache)>400:
                _,old=preview_cache.popitem(last=False);g.DeleteObject(old)
            if thumbs:
                ix=cc.ImageList_Add(thumbs,hb,None)
                if ix>=0:
                    for i in indices:
                        if i>=len(items):continue
                        it=LVITEM();it.mask=2;it.iItem=i;it.iImage=ix
                        SM(controls[35],0x104c,0,C.addressof(it)) # LVM_SETITEMW
    # ListView invalidates the individual item after changing its image.

def refresh(reset=False):
    global page,total,items,root,selected,preview_generation
    if reset:page=1;total=0
    preview_generation+=1
    gen=preview_generation
    p=Path(os.path.expandvars(text(15))).expanduser().resolve()
    kind=['','image','audio','video'][max(0,min(3,SM(controls[32],0x147,0,0)))]
    q=text(31)
    stop_media();selected=None;items=[];root=None;put(36,'')
    clear_list();page_status(True)
    preview_pool.submit(load_page,gen,p,q,kind,page,chosen_category())

def jump_page():
    global page
    try:page=max(1,int(text(53).strip()))
    except ValueError:page_status();return
    # Query clamps against the latest count, including when extraction is active.
    refresh()

def close_preview():
    global preview_generation,preview_closed
    preview_generation+=1;preview_closed=True
    preview_pool.shutdown(wait=True,cancel_futures=True)
    while not preview_queue.empty():
        event=preview_queue.get_nowait()
        if event[0]=='thumb':g.DeleteObject(event[-1])
    for hb in preview_cache.values():g.DeleteObject(hb)
    preview_cache.clear()

def copy_asset():
    if not selected:return
    # Keep a stable snapshot while the modal folder dialog is running.
    asset=selected.copy()
    source_root=root
    path=choose_folder(tr('選擇輸出資料夾','Choose export folder'))
    if path is None:return
    src=source_root/asset['path'];dest=Path(path)/A.safe_name(Path(asset['name']).stem)
    dest=Path(str(dest)+src.suffix)
    if dest.exists():dest=dest.with_stem(dest.stem+'_'+asset['hash'][:10])
    shutil.copyfile(src,dest);msg(str(dest))
def config():
    c=A.default_config()
    for i,key in [(11,'cache'),(13,'game'),(15,'output'),(17,'unity')]:c[key]=text(i)
    for i,key in [(20,'images'),(21,'audio'),(22,'video'),(23,'banks'),(24,'disk'),(25,'test'),(26,'force'),(52,'fast'),(55,'classify')]:c[key]=checked(i)
    c['cache_batch']=True
    return c
def start():
    if A.STATE['running']:return
    c,rt,sources,exe,vgm=A.validate(config())
    A.load_classifier()
    A.CONFIG.parent.mkdir(parents=True,exist_ok=True);A.CONFIG.write_text(json.dumps(c,ensure_ascii=False,indent=2),encoding='utf-8')
    A.STOP.clear();A.progress_begin('extract');tick()
    def run_worker():
        try:
            A.worker(c,rt,sources,exe,vgm)
        except Exception as exc:
            A.log(str(exc)); A.update(message='Failed / 失敗',errors=A.STATE['errors']+1)
        finally:
            if A.STATE['running']:A.progress_finish()
    threading.Thread(target=run_worker,daemon=False).start()
def edit_rules():
    import subprocess
    subprocess.Popen(['notepad.exe',str(A.rules_path())])
def transfer_rules(importing):
    if A.STATE['running']:return
    path=choose_folder(tr('選擇規則 JSON 所在資料夾','Select folder containing rules JSON') if importing else tr('選擇規則匯出資料夾','Select rules export folder'))
    if path is None:return
    target=Path(path)/'classification-rules.json'
    local=A.rules_path()
    if target.resolve()==local.resolve():return
    if importing:
        A.Classifier(json.loads(target.read_text(encoding='utf-8-sig')))
        if u.MessageBoxW(hw,tr('覆蓋目前分類規則？','Replace current classification rules?'),'Limbus Asset Archive',0x24)!=6:return
        shutil.copyfile(local,local.with_suffix('.json.bak'))
        shutil.copyfile(target,local)
    else:
        if target.exists() and u.MessageBoxW(hw,tr('覆蓋目標規則檔？','Overwrite destination rules?'),'Limbus Asset Archive',0x24)!=6:return
        shutil.copyfile(local,target)
    msg(str(target if not importing else local))
def reclassify_existing():
    if A.STATE['running']:return
    rt=A.library(text(15));classifier=A.load_classifier()
    if u.MessageBoxW(hw,tr('依照分類規則移動既有素材並更新索引？不會重新解包。建議先備份素材庫。','Reorganize existing assets and update the index without extracting again? Back up the archive first.'),'Limbus Asset Archive',0x24)!=6:return
    stop_media()
    A.STOP.clear();A.progress_begin('classify');A.update(message='Classifying / 分類中');tick()
    def run():
        try:A.reclassify(rt,classifier)
        except Exception as exc:A.log(str(exc));A.update(message='Failed / 失敗',errors=A.STATE['errors']+1)
        finally:A.progress_finish()
    threading.Thread(target=run,daemon=False).start()
def stop():
    A.cancel()
def switch(m):
    global mode,preview_generation
    if m=='preview' and A.STATE.get('reorganizing'):msg(tr('分類中，請等候完成或停止。','Classification is running; finish or stop it before previewing.'));return
    mode=m
    for i,h in controls.items():
        visible=groups[i] in ('all',m) and not (m=='about' and i in (15,16,43))
        u.ShowWindow(h,5 if visible else 0)
    layout();redraw_buttons()
    if m=='preview':refresh()
    else:preview_generation+=1;stop_media()
def translate():
    global lang
    lang='en' if lang=='zh' else 'zh'
    for i,(a,b) in labels.items():
        if i not in (11,13,15,17,27,31,32,35,36,40,41,53,58,62,64):put(i,tr(a,b))
    kind=max(0,SM(controls[32],0x147,0,0));populate_filter(kind);populate_categories(keep=chosen_category())
    if mode=='preview':refresh()
    u.InvalidateRect(hw,None,True);redraw_buttons();tick()
    try:
        p=A.CONFIG.with_name('language.txt');p.parent.mkdir(parents=True,exist_ok=True);p.write_text(lang)
    except OSError:pass
def fmt_time(seconds):
    if seconds is None:return tr('計算中…','Estimating…')
    sec=max(0,int(seconds));hours,rem=divmod(sec,3600);minutes,sec=divmod(rem,60)
    return f'{hours:02d}:{minutes:02d}:{sec:02d}'

def tick():
    global last_log,progress_view,last_progress_ui
    state=A.progress_snapshot()
    progress_view=state
    f=state['fraction']
    percent='—' if f is None else f'{100*f:.1f}%'
    eta=fmt_time(state['eta']) if state['running'] else '—'
    elapsed=fmt_time(state['elapsed'])
    headline=f"{tr('預估進度','Est. progress')} {percent}   |   {tr('已耗時','Elapsed')} {elapsed}   |   {tr('剩餘時間','ETA')} {eta}   |   {tr('跳過','Skipped')} {state['skipped']}"
    stages={'stage':tr('準備封包','Staging'),'load':tr('讀取封包','Loading'),'decode':tr('音訊解碼','Decoding'),'export':tr('匯出','Exporting'),'metadata':tr('讀取索引','Metadata'),'hash':tr('驗證／分類','Hash/classify'),'wait':tr('等待入庫','Waiting to index'),'index':tr('入庫','Indexing')}
    if state['active']:
        parts=[]
        for lane,stage,detail,a,b in state['active']:
            prefix='FMOD' if lane=='bank' or stage=='decode' else 'Unity' if lane=='unity' else ''
            parts.append((prefix+' '+detail+' '+stages.get(stage,stage)+(f' {a:,}/{b:,}' if b else '')).strip())
        # Two compact lines so parallel jobs stay visible.
        stage_text='   |   '.join(parts[:2])
        if len(parts)>2:stage_text+='\\r\\n'+'   |   '.join(parts[2:])
    else:stage_text=state['message']
    ui=(headline,stage_text,lang,round(f or 0,4),f is None,state['running'])
    if ui!=last_progress_ui:
        last_progress_ui=ui
        put(62,headline);put(64,stage_text)
        u.InvalidateRect(controls[63],None,False)
    elif state['running'] and f is None:
        u.InvalidateRect(controls[63],None,False)
    u.EnableWindow(controls[28],not state['running']);u.EnableWindow(controls[29],state['running'])
    for i in (56,57,60,61):u.EnableWindow(controls[i],not state['running'])
    u.EnableWindow(controls[2],not state.get('reorganizing',False))
    put(41,f"{state['done']}/{state['total']} | "+tr('新增','Added')+f" {state['added']} | "+tr('錯誤','Errors')+f" {state['errors']} | {state['message']}")
    lines='\r\n'.join(state['logs'])
    if lines!=last_log:
        last_log=lines;put(27,lines);SM(controls[27],0xb1,len(lines),len(lines));SM(controls[27],0xb7,0,0)
@CB
def progress_proc(h,m,w,l):
    if m==0x14:return 1
    if m==0xf:
        ps=PS();dc=u.BeginPaint(h,C.byref(ps));r=W.RECT();u.GetClientRect(h,C.byref(r))
        try:
            rect(dc,r,INPUT);frame(dc,r,LINE)
            width=max(0,r.right-4);height=max(0,r.bottom-4)
            fraction=progress_view.get('fraction')
            if fraction is not None:
                fill=int(width*max(0,min(1,fraction)))
                if fill>0:rect(dc,(2,2,2+fill,2+height),GOLD)
            elif progress_view.get('running') and width:
                # Indeterminate moving segment: source scan has no reliable total.
                block=max(1,width//5)
                left=int((time.monotonic()*width/2)%(width+block))-block
                a=max(0,left);b=min(width,left+block)
                if b>a:rect(dc,(2+a,2,2+b,2+height),GOLD)
        finally:u.EndPaint(h,C.byref(ps))
        return 0
    return DW(h,m,w,l)

@CB
def paint_proc(h,m,w,l):
    if m==0x14:return 1
    if m==0xf:
        ps=PS();dc=u.BeginPaint(h,C.byref(ps));r=W.RECT();u.GetClientRect(h,C.byref(r))
        try:
            if not playing:
                rect(dc,r,INPUT)
                if image.value:
                    for y in range(0,r.bottom,16):
                        for x in range(0,r.right,16):
                            rr=W.RECT(x,y,min(x+16,r.right),min(y+16,r.bottom))
                            u.FillRect(dc,C.byref(rr),brush(rgb('59483a') if (x//16+y//16)%2 else rgb('786451')))
                    iw=W.UINT();ih=W.UINT();gp.GdipGetImageWidth(image,C.byref(iw));gp.GdipGetImageHeight(image,C.byref(ih))
                    if iw.value and ih.value:
                        f=min(r.right/iw.value,r.bottom/ih.value,1.0);ww=max(1,int(iw.value*f));hh=max(1,int(ih.value*f));gr=P()
                        if not gp.GdipCreateFromHDC(dc,C.byref(gr)):
                            gp.GdipSetInterpolationMode(gr,7);gp.GdipDrawImageRectI(gr,image,(r.right-ww)//2,(r.bottom-hh)//2,ww,hh);gp.GdipDeleteGraphics(gr)
                else:
                    mid=r.bottom//2
                    if selected:
                        title=tr('音訊素材','AUDIO ASSET') if selected['kind']=='audio' else tr('影片素材','VIDEO ASSET') if selected['kind']=='video' else tr('圖片素材','IMAGE ASSET')
                        sub=tr('按下播放以預覽','Press Play to preview') if selected['kind']!='image' else tr('無法載入圖片','Image unavailable')
                    else:
                        title=tr('素材預覽','ASSET PREVIEW');sub=tr('請從左側選擇一個素材','Select an asset on the left')
                    drawtext(dc,title,(8,mid-32,r.right-8,mid),GOLD,20,700,0x25)
                    drawtext(dc,sub,(8,mid+5,r.right-8,mid+32),MUTED,14,400,0x25)
        finally:u.EndPaint(h,C.byref(ps))
        return 0
    return DW(h,m,w,l)
@CB
def main_proc(h,m,w,l):
    if m in (0x133,0x134,0x135,0x138):
        i=u.GetDlgCtrlID(l) if l else 0
        color=INPUT if i in (11,13,15,17,27,31,32,36,53) or i==58 or m in (0x133,0x134) else SIDE if i==41 else PANEL
        g.SetTextColor(w,LIGHT);g.SetBkColor(w,color);g.SetBkMode(w,2)
        return brush(color)
    if m==0x2b and l:
        di=C.cast(l,C.POINTER(DRAWITEM)).contents
        if di.CtlType==4 and di.CtlID in controls:
            draw_button(di);return 1
    if not ready and m != 2:
        return DW(h,m,w,l)
    try:
        if m==0xf:draw_shell(h);return 0
        if m==0x14:return 1
        if m==5:
            if w!=1:layout()
            return 0
        if m==0x24 and l:
            mmx=C.cast(l,C.POINTER(MINMAX)).contents
            mmx.minTrackSize.x=980;mmx.minTrackSize.y=770
            return 0
        if m==0x4e and l and not refreshing:
            n=C.cast(l,C.POINTER(NMHDR)).contents
            if n.idFrom==35 and n.code==C.c_uint(-101).value:
                v=C.cast(l,C.POINTER(NMLISTVIEW)).contents
                if v.uNewState&2 and not v.uOldState&2:choose()
                return 0
        if m==0x111:
            i=w&0xffff;code=(w>>16)&0xffff
            if i==35 and code==1:choose()
            elif i in (32,58) and code==1 and mode=='preview':refresh(True)
            elif code==0:
                if i in CHECKS:check(i,not checked(i))
                elif i==1:switch('extract')
                elif i==2:switch('preview')
                elif i==5:switch('about')
                elif i==3:translate()
                elif i in (12,14,16):folder(i-1)
                elif i==28:start()
                elif i==29:stop()
                elif i==56:reclassify_existing()
                elif i==57:edit_rules()
                elif i==60:transfer_rules(True)
                elif i==61:transfer_rules(False)
                elif i==30:refresh(True)
                elif i==33:
                    global page
                    page=max(1,page-1);refresh()
                elif i==34:page+=1;refresh()
                elif i==54:jump_page()
                elif i==37:play()
                elif i==38:
                    if playing:stop_media()
                elif i==39:copy_asset()
            return 0
        if m==0x113:
            if w==2:pump_preview()
            else:tick()
            return 0
        if m==0x10:
            if A.STATE['running']:
                if u.MessageBoxW(h,tr('仍在解包，停止並關閉？','Extraction is running. Stop and close?'),'Limbus Asset Archive',0x24)!=6:return 0
                stop()
            stop_media();u.DestroyWindow(h);return 0
        if m==2:
            close_preview()
            if thumbs:cc.ImageList_Destroy(thumbs)
            u.PostQuitMessage(0);return 0
    except Exception as e:
        trace(traceback.format_exc());msg(str(e))
    return DW(h,m,w,l)
def main():
    global hw,canvas,lang,ready,logo
    trace('main entered')
    try:lang=A.CONFIG.with_name('language.txt').read_text().strip()
    except OSError:pass
    if lang not in ('zh','en'):lang='zh'
    ole.CoInitialize(None);tok=U()
    rc=gp.GdiplusStartup(C.byref(tok),C.byref(GSI(1,None,False,False)),None)
    if rc:raise RuntimeError(f'GDI+ startup failed: {rc}')
    trace('GDI+ initialized')
    if gp.GdipLoadImageFromFile(str(A.BASE/'limbus-logo.png'),C.byref(logo)):logo=P()
    icon=u.LoadImageW(None,str(A.BASE/'icon.ico'),1,0,0,0x10|0x40)
    background_brush=brush(BG)
    for name,proc in [('LaaDesktop',main_proc),('LaaPreview',paint_proc),('LaaProgress',progress_proc)]:
        wc=WC(3,proc,0,0,INST,icon,u.LoadCursorW(None,P(32512)),background_brush,None,name)
        if not u.RegisterClassW(C.byref(wc)):raise C.WinError(C.get_last_error())
    trace('Window classes registered; creating main window')
    hw=CW(0,'LaaDesktop','Limbus Asset Archive 0.3.7 | 跨越死亡 · Crossing Dead',0x02cf0000,60,35,1180,850,None,None,INST,None)
    if not hw:raise C.WinError(C.get_last_error())
    trace(f'Main window created: {hw}')
    u.ShowWindow(hw,1)
    try:
        dwm=C.WinDLL('dwmapi');api(dwm,'DwmSetWindowAttribute',L,[P,W.DWORD,P,W.DWORD])
        one=C.c_int(1);dwm.DwmSetWindowAttribute(hw,20,C.byref(one),C.sizeof(one))
    except OSError:pass
    trace('Main window shown')
    def b(i,a,e,x,y,w,h=30,group='all'):return ctrl(i,'BUTTON',a,e,x,y,w,h,TAB,group)
    def st(i,a,e,x,y,w,h=24,group='all'):return ctrl(i,'STATIC',a,e,x,y,w,h,0,group)
    def ed(i,x,y,w,h=28,group='all',extra=0):return ctrl(i,'EDIT','','',x,y,w,h,TAB|0x80|extra,group,0)
    b(1,'解包','Extract',16,12,130);b(2,'素材預覽','Preview',154,12,130);b(3,'English','繁體中文',990,12,125);b(5,'關於','About',16,200,160)
    st(10,'Unity 快取','Unity cache',16,65,200,group='extract');ed(11,220,62,785,group='extract');b(12,'瀏覽','Browse',1012,62,102,group='extract')
    st(42,'Steam 遊戲目錄','Steam game folder',16,105,200,group='extract');ed(13,220,102,785,group='extract');b(14,'瀏覽','Browse',1012,102,102,group='extract')
    st(43,'素材庫／輸出目錄','Archive / output',16,145,200,group='all');ed(15,220,142,785);b(16,'瀏覽','Browse',1012,142,102)
    st(44,'Unity 版本','Unity version',16,185,200,group='extract');ed(17,220,182,230,group='extract')
    for i,a,e,x,y in [(20,'PNG 圖片','PNG images',16,230),(21,'Unity 音訊','Unity audio',250,230),(22,'影片','Video',490,230),(23,'FMOD 音訊','FMOD banks',730,230),(24,'磁碟解壓','Disk decompression',16,270),(25,'小規模測試','Sample test',250,270),(26,'強制重解','Force re-extract',490,270),(52,'高速解包','Fast extraction',730,270)]:
        ctrl(i,'BUTTON',a,e,x,y,220,30,TAB|3,'extract')
    ctrl(55,'BUTTON','解包時自動分類','Auto classify',0,0,200,30,TAB|3,'extract')
    b(56,'重新分類既有素材','Reclassify archive',0,0,180,group='extract');b(57,'編輯分類規則','Edit rules',0,0,150,group='extract')
    b(60,'匯入分類規則','Import rules',0,0,190,group='about');b(61,'匯出分類規則','Export rules',0,0,190,group='about')
    b(28,'開始解包','Start extraction',16,310,180,group='extract');b(29,'停止','Stop',205,310,120,group='extract')
    st(62,'','',0,0,200,25,'extract');ctrl(63,'LaaProgress','','',0,0,200,19,0,'extract');st(64,'','',0,0,200,38,'extract')
    ed(27,16,355,1098,320,'extract',0x4|0x800|0x1000|0x200000|0x40)
    st(46,'搜尋','Search',16,65,80,group='preview');ed(31,100,62,410,group='preview')
    ctrl(32,'COMBOBOX','','',520,62,140,140,TAB|3|0x200000,'preview')
    populate_filter()
    st(59,'素材分類','Category',0,0,150,group='preview');ctrl(58,'COMBOBOX','','',0,0,350,360,TAB|3|0x200000,'preview');populate_categories()
    b(30,'搜尋／重新整理','Search / refresh',675,62,170,group='preview');b(33,'上一頁','Previous',16,190,120,group='preview');b(34,'下一頁','Next',145,190,120,group='preview');st(40,'','',280,196,300,group='preview');ed(53,800,190,68,group='preview',extra=0x2000);b(54,'跳轉頁碼','Go to page',875,190,94,group='preview')
    ctrl(35,'SysListView32','','',16,230,455,440,TAB|0x200000|4|8,'preview');SM(controls[35],0x1035,0,(136<<16)|135)
    SM(controls[35],0x1001,0,INPUT);SM(controls[35],0x1024,0,LIGHT);SM(controls[35],0x1026,0,INPUT)
    canvas=ctrl(50,'LaaPreview','','',486,230,628,290,0,'preview')
    ed(36,486,530,628,92,'preview',0x4|0x800|0x1000|0x200000|0x40)
    b(37,'播放','Play',486,632,100,group='preview');b(38,'停止播放','Stop playback',595,632,140,group='preview');b(39,'另存素材','Export asset',745,632,150,group='preview')
    st(41,'','',16,690,1098)
    trace("Loading configuration")
    c=A.default_config()
    trace("Configuration loaded")
    for i,key in [(11,'cache'),(13,'game'),(15,'output'),(17,'unity')]:put(i,c[key])
    for i,key in [(20,'images'),(21,'audio'),(22,'video'),(23,'banks'),(24,'disk'),(25,'test'),(26,'force'),(52,'fast'),(55,'classify')]:check(i,c[key] if key!='banks' else c.get(key,True))
    switch('extract');ready=True;u.ShowWindow(hw,5);u.InvalidateRect(hw,None,True);redraw_buttons();u.SetTimer(hw,1,500,None);u.SetTimer(hw,2,40,None)
    trace('UI initialized; entering message loop')
    faulthandler.cancel_dump_traceback_later()
    message=W.MSG()
    while u.GetMessageW(C.byref(message),None,0,0)>0:
        if message.message==0x100 and message.wParam==13 and u.GetFocus()==controls[53]:
            jump_page();continue
        u.TranslateMessage(C.byref(message));u.DispatchMessageW(C.byref(message))
    if logo.value:gp.GdipDisposeImage(logo)
    for obj in list(brushcache.values())+list(fonts.values()):
        if obj:g.DeleteObject(obj)
    gp.GdiplusShutdown(tok)
    trace('Message loop ended')
if __name__=='__main__':
    try:
        main()
    except BaseException:
        startup_error(*sys.exc_info())
        sys.exit(1)
    finally:
        faulthandler.cancel_dump_traceback_later()
