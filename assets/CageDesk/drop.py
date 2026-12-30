"""One-shot X11 URI drop. Input is length-delimited, never shell commands."""
import ctypes as c, json, os, sys, time, tempfile, pathlib, subprocess
from ctypes import c_int as I, c_ulong as U, c_void_p as P, byref as ref

def require(ok, reason):
    if not ok:
        print(reason, flush=True)
        raise SystemExit(1)

lib=c.CDLL('libX11.so.6')
lib.XOpenDisplay.restype=P
d=P(lib.XOpenDisplay(b':1'))
require(d,'display')
def atom(name):
    return lib.XInternAtom(d,name.encode(),0)

class Client(c.Structure):
    _fields_=[('type',I),('serial',U),('send',I),('display',P),('win',U),
              ('message',U),('format',I),('data',c.c_long*5)]
class Selection(c.Structure):
    _fields_=Client._fields_[:4]+[(n,U) for n in ('requestor','selection','target','prop','time')]
class Request(c.Structure):
    _fields_=Client._fields_[:4]+[('owner',U)]+Selection._fields_[4:]
class Event(c.Union):
    _fields_=[('msg',Client),('req',Request),('sel',Selection),('pad',c.c_long*24)]
root=lib.XDefaultRootWindow(d)
screen=lib.XDefaultScreen(d)
width=lib.XDisplayWidth(d,screen)
height=lib.XDisplayHeight(d,screen)
info=json.loads(sys.stdin.buffer.readline(16384))
x,y=int(width*info['x']),int(height*info['y'])
require(0<=x<width and 0<=y<height,'position')
target=int(subprocess.check_output(['xdotool','getactivewindow']))
def check():
    top=root
    for _ in range(12):
        a,b,child=I(),I(),U()
        lib.XTranslateCoordinates(d,root,top,x,y,ref(a),ref(b),ref(child))
        top=child.value
        if top==target or not top:break
    require(top==target,'target')
    props=subprocess.check_output(['xprop','-id',str(target),'WM_CLASS','XdndAware'])
    require(b'"com.anthropic.Claude"' in props and b'XdndAware(ATOM)' in props,'target')
check()
src=lib.XCreateSimpleWindow(d,root,0,0,1,1,0,0,0)
sel=atom('XdndSelection')
uri=atom('text/uri-list')
action=atom('XdndActionCopy')
def send(name,*args):
    ev=Event()
    ev.msg=Client(33,0,1,d,target,atom(name),32,(c.c_long*5)(src,*args))
    lib.XSendEvent(d,target,0,0,ref(ev))
    lib.XFlush(d)

def transfer(data):
    require(not lib.XGetSelectionOwner(d,sel),'busy')
    lib.XSetSelectionOwner(d,sel,src,0)
    require(lib.XGetSelectionOwner(d,sel)==src,'busy')
    send('XdndEnter',5<<24,uri,0,0)
    send('XdndPosition',0,(x<<16)|y,0,action)
    attempts=0
    dropped=False
    end=time.monotonic()+8
    while time.monotonic()<end:
        if not lib.XPending(d):
            time.sleep(.01)
            continue
        e=Event()
        lib.XNextEvent(d,ref(e))
        m=e.msg
        if m.type==33 and m.data[0]==target:
            if m.message==atom('XdndStatus') and not dropped:
                if not m.data[1]&1:
                    attempts+=1
                    if attempts<6:
                        time.sleep(.12)
                        send('XdndPosition',0,((x+attempts)<<16)|y,0,action)
                        continue
                    send('XdndLeave')
                    require(False,'rejected')
                check()
                send('XdndDrop',0,0)
                dropped=True
            elif m.message==atom('XdndFinished') and dropped:
                require(m.data[1]&1,'rejected')
                return
        elif m.type==30 and e.req.selection==sel:
            r=e.req
            out=Event()
            prop=r.prop or r.target
            if r.target==uri:
                lib.XChangeProperty(d,r.requestor,prop,uri,8,0,data,len(data))
            elif r.target==atom('TARGETS'):
                lib.XChangeProperty(d,r.requestor,prop,4,32,0,ref(U(uri)),1)
            else:
                prop=0
            out.sel=Selection(31,0,1,d,r.requestor,sel,r.target,prop,r.time)
            lib.XSendEvent(d,r.requestor,0,0,ref(out))
            lib.XFlush(d)
    send('XdndLeave')
    require(False,'timeout')

with tempfile.TemporaryDirectory(prefix='cagedesk-drop-',dir='/tmp') as folder:
    files=[]
    total=0
    for name,size in info['files']:
        require(name not in ('','.','..') and '/' not in name and 0<size<=32*1024*1024,'file')
        total+=size
        require(total<=64*1024*1024,'size')
        path=pathlib.Path(folder,name)
        with path.open('xb') as f:
            while size:
                chunk=sys.stdin.buffer.read(min(256*1024,size))
                require(chunk,'incomplete')
                f.write(chunk)
                size-=len(chunk)
        files.append(path.as_uri())
    check()
    try:
        transfer(('\r\n'.join(files)+'\r\n').encode())
    finally:
        lib.XCloseDisplay(d)
    print('OK',flush=True)
    time.sleep(45)
