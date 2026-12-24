import ctypes as C, ctypes.util, os, re
from pathlib import Path
os.environ['EGL_PLATFORM']='surfaceless'
e=C.CDLL(ctypes.util.find_library('EGL')); g=C.CDLL(ctypes.util.find_library('GL'))
P=C.c_void_p; I=C.c_int
e.eglGetDisplay.argtypes=[P];e.eglGetDisplay.restype=P
e.eglInitialize.argtypes=[P,C.POINTER(I),C.POINTER(I)];e.eglInitialize.restype=I
e.eglBindAPI.argtypes=[C.c_uint];e.eglBindAPI.restype=I
e.eglChooseConfig.argtypes=[P,C.POINTER(I),C.POINTER(P),I,C.POINTER(I)];e.eglChooseConfig.restype=I
e.eglCreatePbufferSurface.argtypes=[P,P,C.POINTER(I)];e.eglCreatePbufferSurface.restype=P
e.eglCreateContext.argtypes=[P,P,P,C.POINTER(I)];e.eglCreateContext.restype=P
e.eglMakeCurrent.argtypes=[P,P,P,P];e.eglMakeCurrent.restype=I
d=e.eglGetDisplay(None);maj=I();minor=I();assert e.eglInitialize(d,C.byref(maj),C.byref(minor));assert e.eglBindAPI(0x30A2)
a=(I*9)(0x3033,1,0x3040,8,0x3024,8,0x3023,8,0x3038);cfg=P();n=I();assert e.eglChooseConfig(d,a,C.byref(cfg),1,C.byref(n)) and n.value
pb=(I*5)(0x3057,32,0x3056,32,0x3038);surf=e.eglCreatePbufferSurface(d,cfg,pb);assert surf
ctxa=(I*7)(0x3098,3,0x30FB,2,0x30FD,1,0x3038);ctx=e.eglCreateContext(d,cfg,None,ctxa);assert ctx;assert e.eglMakeCurrent(d,surf,surf,ctx)
g.glCreateShader.argtypes=[C.c_uint];g.glCreateShader.restype=C.c_uint
g.glShaderSource.argtypes=[C.c_uint,I,C.POINTER(C.c_char_p),C.POINTER(I)]
g.glCompileShader.argtypes=[C.c_uint];g.glGetShaderiv.argtypes=[C.c_uint,C.c_uint,C.POINTER(I)]
g.glGetShaderInfoLog.argtypes=[C.c_uint,I,C.POINTER(I),C.c_char_p]
source = (Path(__file__).resolve().parents[1] / 'native_gui/src/com/astrenclient/nativegui/NativeGui.java').read_text(encoding="utf-8")
matches = dict(re.findall(r'String (vs|fs)="((?:\\.|[^"\\])*)"', source))
assert set(matches) == {'vs', 'fs'}, 'Could not locate shader sources'
sources = [bytes(matches[name], 'utf-8').decode('unicode_escape') for name in ('vs', 'fs')]

for ty,s in zip((0x8B31,0x8B30),sources):
 shader=g.glCreateShader(ty); st=C.c_char_p(s.encode());g.glShaderSource(shader,1,C.byref(st),None);g.glCompileShader(shader);ok=I();g.glGetShaderiv(shader,0x8B81,C.byref(ok));log=C.create_string_buffer(4096);g.glGetShaderInfoLog(shader,4096,None,log);print('shader',ty,'OK' if ok.value else 'FAIL',log.value.decode());assert ok.value
