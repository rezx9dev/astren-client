package com.astrenclient.nativegui;

import java.awt.AlphaComposite;
import java.awt.Color;
import java.awt.Font;
import java.awt.FontMetrics;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.reflect.Method;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.util.ArrayDeque;
import java.util.Properties;

/** GL 3.2 in-frame UI. No Minecraft mapping or loader classes are linked. */
public final class NativeGui {
    private static final int ARRAY_BUFFER=0x8892, STREAM_DRAW=0x88E0, FLOAT=0x1406, TRIANGLES=4;
    private static final int VERTEX_SHADER=0x8B31, FRAGMENT_SHADER=0x8B30, COMPILE_STATUS=0x8B81, LINK_STATUS=0x8B82;
    private static final int TEXTURE_2D=0x0DE1, TEXTURE0=0x84C0, RGBA=0x1908, UNSIGNED_BYTE=0x1401;
    private static final int BLEND=0x0BE2, DEPTH_TEST=0x0B71, CULL_FACE=0x0B44, SCISSOR_TEST=0x0C11;
    private static final int SRC_ALPHA=0x0302, ONE_MINUS_SRC_ALPHA=0x0303;
    private static final int CURSOR=0x33001, CURSOR_NORMAL=0x34001;
    private static final int RIGHT_SHIFT=344, ESCAPE=256, MOUSE_LEFT=0;
    private static Class<?> gl11, gl13, gl14, gl15, gl20, gl30, glfw;
    private static int program, vao, vbo, texture, colorLoc, viewportLoc, texLoc, samplerLoc;
    private static boolean initialized, failed, menu, oldShift, oldEscape, oldMouse;
    private static int previousCursor, width=1, height=1, fps, frames;
    private static long frameStart=System.nanoTime();
    private static boolean showFps=true, showClock=false, showCps=false, showKeys=false;
    private static boolean keyW, keyA, keyS, keyD;
    private static final ArrayDeque<Long> clicks = new ArrayDeque<Long>();
    private static Path settings;
    private static final FloatBuffer VERTICES = ByteBuffer.allocateDirect(24 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer();
    private static FloatBuffer textVertices = ByteBuffer.allocateDirect(24 * 4 * 128).order(ByteOrder.nativeOrder()).asFloatBuffer();
    private static final java.util.Map<String, Method> METHODS = new java.util.HashMap<String, Method>();
    private NativeGui() {}

    private static Class<?> loadClass(String name) throws ClassNotFoundException {
        ClassLoader loader = Thread.currentThread().getContextClassLoader();
        return loader != null ? Class.forName(name, true, loader) : Class.forName(name);
    }
    private static Object call(Class<?> c, String name, Class<?>[] types, Object... args) throws Exception {
        String signature = c.getName() + "." + name + java.util.Arrays.toString(types);
        Method m = METHODS.get(signature);
        if (m == null) { m = c.getMethod(name, types); METHODS.put(signature, m); }
        return m.invoke(null, args);
    }
    private static int integer(Class<?> c, String n, Class<?>[] t, Object... a) throws Exception {
        return ((Number) call(c,n,t,a)).intValue();
    }
    private static void gl(String n, int x) throws Exception { call(gl11,n,new Class<?>[]{int.class},x); }
    private static int get(int key) throws Exception { return integer(gl11,"glGetInteger",new Class<?>[]{int.class},key); }
    private static boolean enabled(int key) throws Exception { return ((Boolean)call(gl11,"glIsEnabled",new Class<?>[]{int.class},key)).booleanValue(); }
    private static void setEnabled(int key, boolean value) throws Exception { gl(value ? "glEnable" : "glDisable",key); }
    private static int key(long window, int code) throws Exception { return integer(glfw,"glfwGetKey",new Class<?>[]{long.class,int.class},window,code); }
    private static int mouse(long window) throws Exception { return integer(glfw,"glfwGetMouseButton",new Class<?>[]{long.class,int.class},window,MOUSE_LEFT); }
    private static int cursorMode(long window) throws Exception { return integer(glfw,"glfwGetInputMode",new Class<?>[]{long.class,int.class},window,CURSOR); }
    private static void cursorMode(long window,int mode) throws Exception { call(glfw,"glfwSetInputMode",new Class<?>[]{long.class,int.class,int.class},window,CURSOR,mode); }
    private static float[] cursor(long window) throws Exception {
        double[] x={0}, y={0};
        call(glfw,"glfwGetCursorPos",new Class<?>[]{long.class,double[].class,double[].class},window,x,y);
        int[] winW={1}, winH={1};
        call(glfw,"glfwGetWindowSize",new Class<?>[]{long.class,int[].class,int[].class},window,winW,winH);
        return new float[]{(float)(x[0]*width/Math.max(1,winW[0])),(float)(y[0]*height/Math.max(1,winH[0]))};
    }
    private static void load() {
        String p=System.getProperty("obsidian.shiftgui_config", "config/obsidian-shiftgui.json");
        Path parent=Paths.get(p).toAbsolutePath().getParent();
        settings=(parent==null ? Paths.get("config") : parent).resolve("obsidian-native-ui.properties");
        Properties prop=new Properties();
        try(InputStream in=Files.newInputStream(settings)) { prop.load(in); } catch(Exception ignored) {}
        showFps=Boolean.parseBoolean(prop.getProperty("fps","true"));
        showClock=Boolean.parseBoolean(prop.getProperty("clock","false"));
        showCps=Boolean.parseBoolean(prop.getProperty("cps","false"));
        showKeys=Boolean.parseBoolean(prop.getProperty("keystrokes","false"));
    }
    private static void save() {
        try {
            Files.createDirectories(settings.getParent());
            Path tmp=Files.createTempFile(settings.getParent(),"obsidian-native-", ".tmp");
            try {
                Properties p=new Properties(); p.setProperty("fps",String.valueOf(showFps));
                p.setProperty("clock",String.valueOf(showClock)); p.setProperty("cps",String.valueOf(showCps));
                p.setProperty("keystrokes",String.valueOf(showKeys));
                try(OutputStream out=Files.newOutputStream(tmp)) { p.store(out,"Obsidian native HUD"); }
                try { Files.move(tmp,settings,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING); }
                catch(java.nio.file.AtomicMoveNotSupportedException e) { Files.move(tmp,settings,StandardCopyOption.REPLACE_EXISTING); }
            } finally { Files.deleteIfExists(tmp); }
        } catch(Exception e) { System.err.println("[Astren] Could not save native HUD settings: "+e); }
    }
    private static int shader(int type,String source) throws Exception {
        int id=integer(gl20,"glCreateShader",new Class<?>[]{int.class},type);
        call(gl20,"glShaderSource",new Class<?>[]{int.class,CharSequence.class},id,source);
        call(gl20,"glCompileShader",new Class<?>[]{int.class},id);
        if(integer(gl20,"glGetShaderi",new Class<?>[]{int.class,int.class},id,COMPILE_STATUS)==0)
            throw new IllegalStateException("Shader compile failed: "+call(gl20,"glGetShaderInfoLog",new Class<?>[]{int.class},id));
        return id;
    }
    private static void init() throws Exception {
        gl11=loadClass("org.lwjgl.opengl.GL11C"); gl13=loadClass("org.lwjgl.opengl.GL13C");
        gl14=loadClass("org.lwjgl.opengl.GL14C"); gl15=loadClass("org.lwjgl.opengl.GL15C");
        gl20=loadClass("org.lwjgl.opengl.GL20C"); gl30=loadClass("org.lwjgl.opengl.GL30C");
        glfw=loadClass("org.lwjgl.glfw.GLFW"); load();
        String vs="#version 150\nin vec2 pos; in vec2 uv; out vec2 texCoord; uniform vec2 screenSize; void main(){ vec2 p=pos/screenSize*2.0-1.0; gl_Position=vec4(p.x,-p.y,0,1); texCoord=uv; }";
        String fs="#version 150\nin vec2 texCoord; out vec4 fragColor; uniform sampler2D tex; uniform vec4 color; uniform int textured; void main(){ fragColor=color*(textured==1?texture(tex,texCoord):vec4(1.0)); }";
        int v=shader(VERTEX_SHADER,vs), f=shader(FRAGMENT_SHADER,fs);
        program=integer(gl20,"glCreateProgram",new Class<?>[]{});
        call(gl20,"glAttachShader",new Class<?>[]{int.class,int.class},program,v);
        call(gl20,"glAttachShader",new Class<?>[]{int.class,int.class},program,f);
        call(gl20,"glBindAttribLocation",new Class<?>[]{int.class,int.class,CharSequence.class},program,0,"pos");
        call(gl20,"glBindAttribLocation",new Class<?>[]{int.class,int.class,CharSequence.class},program,1,"uv");
        call(gl20,"glLinkProgram",new Class<?>[]{int.class},program);
        if(integer(gl20,"glGetProgrami",new Class<?>[]{int.class,int.class},program,LINK_STATUS)==0)
            throw new IllegalStateException("Native GUI shader link failed");
        call(gl20,"glDeleteShader",new Class<?>[]{int.class},v); call(gl20,"glDeleteShader",new Class<?>[]{int.class},f);
        colorLoc=integer(gl20,"glGetUniformLocation",new Class<?>[]{int.class,CharSequence.class},program,"color");
        viewportLoc=integer(gl20,"glGetUniformLocation",new Class<?>[]{int.class,CharSequence.class},program,"screenSize");
        texLoc=integer(gl20,"glGetUniformLocation",new Class<?>[]{int.class,CharSequence.class},program,"textured");
        samplerLoc=integer(gl20,"glGetUniformLocation",new Class<?>[]{int.class,CharSequence.class},program,"tex");
        vao=integer(gl30,"glGenVertexArrays",new Class<?>[]{}); vbo=integer(gl15,"glGenBuffers",new Class<?>[]{});
        texture=createFontTexture(); initialized=true;
    }
    private static int createFontTexture() throws Exception {
        int cell=24, size=384;
        BufferedImage image=new BufferedImage(size,size,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=image.createGraphics(); g.setComposite(AlphaComposite.Src); g.setColor(Color.WHITE);
        g.setFont(new Font("SansSerif",Font.PLAIN,17)); FontMetrics metrics=g.getFontMetrics();
        for(int i=32;i<127;i++) g.drawString(String.valueOf((char)i),(i%16)*cell+2,(i/16)*cell+metrics.getAscent());
        g.dispose(); ByteBuffer buf=ByteBuffer.allocateDirect(size*size*4);
        for(int y=0;y<size;y++) for(int x=0;x<size;x++) { int argb=image.getRGB(x,y); buf.put((byte)255).put((byte)255).put((byte)255).put((byte)(argb>>>24)); }
        buf.flip(); int id=integer(gl11,"glGenTextures",new Class<?>[]{});
        call(gl11,"glBindTexture",new Class<?>[]{int.class,int.class},TEXTURE_2D,id);
        call(gl11,"glTexParameteri",new Class<?>[]{int.class,int.class,int.class},TEXTURE_2D,0x2801,0x2601);
        call(gl11,"glTexParameteri",new Class<?>[]{int.class,int.class,int.class},TEXTURE_2D,0x2800,0x2601);
        call(gl11,"glTexImage2D",new Class<?>[]{int.class,int.class,int.class,int.class,int.class,int.class,int.class,int.class,ByteBuffer.class},TEXTURE_2D,0,RGBA,size,size,0,RGBA,UNSIGNED_BYTE,buf);
        return id;
    }
    private static void quad(float x,float y,float w,float h,float u,float v,float uw,float vh,float r,float g,float b,float alpha,boolean textured) throws Exception {
        float[] points={x,y,u,v, x+w,y,u+uw,v, x+w,y+h,u+uw,v+vh, x,y,u,v, x+w,y+h,u+uw,v+vh, x,y+h,u,v+vh};
        VERTICES.clear(); VERTICES.put(points).flip();
        call(gl15,"glBufferData",new Class<?>[]{int.class,FloatBuffer.class,int.class},ARRAY_BUFFER,VERTICES,STREAM_DRAW);
        call(gl20,"glUniform4f",new Class<?>[]{int.class,float.class,float.class,float.class,float.class},colorLoc,r,g,b,alpha);
        call(gl20,"glUniform1i",new Class<?>[]{int.class,int.class},texLoc,textured?1:0);
        call(gl11,"glDrawArrays",new Class<?>[]{int.class,int.class,int.class},TRIANGLES,0,6);
    }
    private static void text(float x,float y,String value,float scale,float r,float g,float b) throws Exception {
        int needed = Math.max(1, value.length()) * 24;
        if (textVertices.capacity() < needed)
            textVertices = ByteBuffer.allocateDirect(needed * 4).order(ByteOrder.nativeOrder()).asFloatBuffer();
        textVertices.clear();
        int glyphs = 0;
        for (int i=0;i<value.length();i++) {
            int c=value.charAt(i); if(c<32||c>126)c=63;
            if(c!=32) {
                float u=(c%16)/16f, v=(c/16)/16f, du=1f/16f, dv=1f/16f, w=24*scale, h=24*scale;
                textVertices.put(x).put(y).put(u).put(v);
                textVertices.put(x+w).put(y).put(u+du).put(v);
                textVertices.put(x+w).put(y+h).put(u+du).put(v+dv);
                textVertices.put(x).put(y).put(u).put(v);
                textVertices.put(x+w).put(y+h).put(u+du).put(v+dv);
                textVertices.put(x).put(y+h).put(u).put(v+dv);
                glyphs++;
            }
            x+=12*scale;
        }
        if(glyphs==0)return;
        textVertices.flip();
        call(gl15,"glBufferData",new Class<?>[]{int.class,FloatBuffer.class,int.class},ARRAY_BUFFER,textVertices,STREAM_DRAW);
        call(gl20,"glUniform4f",new Class<?>[]{int.class,float.class,float.class,float.class,float.class},colorLoc,r,g,b,1f);
        call(gl20,"glUniform1i",new Class<?>[]{int.class,int.class},texLoc,1);
        call(gl11,"glDrawArrays",new Class<?>[]{int.class,int.class,int.class},TRIANGLES,0,glyphs*6);
    }
    private static void rect(float x,float y,float w,float h,float r,float g,float b,float a) throws Exception { quad(x,y,w,h,0,0,0,0,r,g,b,a,false); }
    private static boolean hit(float[] mouse,float x,float y,float w,float h){return mouse[0]>=x&&mouse[0]<x+w&&mouse[1]>=y&&mouse[1]<y+h;}
    private static void button(float x,float y,float w,String label,boolean on,float[] mouse,boolean pressed,int which) throws Exception {
        boolean hover=hit(mouse,x,y,w,40);
        rect(x,y,w,40,hover?.19f:.13f,hover?.20f:.15f,hover?.28f:.21f,.96f);
        text(x+14,y+10,label,.73f,.96f,.96f,1f);
        text(x+w-56,y+10,on?"ON":"OFF",.73f,on?.62f:.62f,on?.89f:.66f,on?1f:.72f);
        if(hover&&pressed){ if(which==0)showFps=!showFps; else if(which==1)showClock=!showClock; else if(which==2)showCps=!showCps; else showKeys=!showKeys; save(); }
    }
    private static void keycap(float x, float y, String label, boolean down) throws Exception {
        rect(x,y,28,28,down?.50f:.04f,down?.37f:.05f,down?.86f:.08f,down?.95f:.72f);
        text(x+9,y+5,label,.70f,1,1,1);
    }
    private static void paint(float[] mouse,boolean pressed) throws Exception {
        if(showFps){rect(10,10,104,28,.04f,.05f,.08f,.72f); text(17,15,fps+" FPS",.7f,1,1,1);}
        if(showClock){rect(10,42,104,28,.04f,.05f,.08f,.72f);text(17,47,new java.text.SimpleDateFormat("HH:mm").format(new java.util.Date()),.7f,1,1,1);}
        if(showCps){rect(10,74,104,28,.04f,.05f,.08f,.72f);text(17,79,clicks.size()+" CPS",.7f,1,1,1);}
        if(showKeys){
            float x=width-108, y=10;
            keycap(x+30,y,"W",keyW); keycap(x,y+30,"A",keyA);
            keycap(x+30,y+30,"S",keyS); keycap(x+60,y+30,"D",keyD);
        }
        if(!menu)return;
        rect(0,0,width,height,.015f,.02f,.04f,.68f);
        float w=Math.min(540,width-30), h=300, x=(width-w)/2, y=(height-h)/2;
        rect(x,y,w,h,.055f,.065f,.095f,.98f); rect(x,y,w,4,.55f,.36f,1,1);
        text(x+22,y+20,"OBSIDIAN",1f,.95f,.94f,1f); text(x+22,y+49,"NATIVE HUD",.68f,.63f,.65f,.75f);
        text(x+22,y+78,"Right Shift or Escape closes this menu",.62f,.67f,.69f,.77f);
        button(x+22,y+112,w-44,"FPS",showFps,mouse,pressed,0);
        button(x+22,y+160,w-44,"CLOCK",showClock,mouse,pressed,1);
        button(x+22,y+208,w-44,"LEFT CPS",showCps,mouse,pressed,2);
        button(x+22,y+256,w-44,"KEYSTROKES (WASD)",showKeys,mouse,pressed,3);
    }
    public static void onFrame(long window) {
        if(failed)return;
        try {
            long now=System.nanoTime(); frames++;
            if(now-frameStart>=500000000L){fps=(int)(frames*1000000000L/(now-frameStart));frames=0;frameStart=now;}
            int[] fbW={1}, fbH={1};
            if(glfw==null)glfw=loadClass("org.lwjgl.glfw.GLFW");
            call(glfw,"glfwGetFramebufferSize",new Class<?>[]{long.class,int[].class,int[].class},window,fbW,fbH);
            width=fbW[0]; height=fbH[0]; if(width<=0||height<=0)return;
            boolean shift=key(window,RIGHT_SHIFT)==1, escape=key(window,ESCAPE)==1, down=mouse(window)==1;
            if(showKeys) { keyW=key(window,87)==1; keyA=key(window,65)==1; keyS=key(window,83)==1; keyD=key(window,68)==1; }
            if(shift&&!oldShift){menu=!menu; if(menu){previousCursor=cursorMode(window);cursorMode(window,CURSOR_NORMAL);}else cursorMode(window,previousCursor);}
            if(menu&&escape&&!oldEscape){menu=false;cursorMode(window,previousCursor);}
            boolean click=down&&!oldMouse;
            if(click&&!menu)clicks.addLast(now);
            while(!clicks.isEmpty()&&now-clicks.peekFirst()>1000000000L)clicks.removeFirst();
            oldShift=shift;oldEscape=escape;oldMouse=down;
            int oldProgram=0, oldVao=0, oldBuffer=0, oldActive=0, oldTexture=0, oldSrcRgb=0, oldDstRgb=0, oldSrcA=0, oldDstA=0;
            boolean blend=false, depth=false, cull=false, scissor=false, saved=false;
            if(!initialized) {
                // Initialization creates a texture; preserve the current binding too.
                gl11=loadClass("org.lwjgl.opengl.GL11C"); int old=get(0x8069);
                try{init();}finally{call(gl11,"glBindTexture",new Class<?>[]{int.class,int.class},TEXTURE_2D,old);}
            }
            try {
                oldProgram=get(0x8B8D);oldVao=get(0x85B5);oldBuffer=get(0x8894);oldActive=get(0x84E0);
                blend=enabled(BLEND);depth=enabled(DEPTH_TEST);cull=enabled(CULL_FACE);scissor=enabled(SCISSOR_TEST);
                oldSrcRgb=get(0x80C9);oldDstRgb=get(0x80C8);oldSrcA=get(0x80CB);oldDstA=get(0x80CA);
                call(gl13,"glActiveTexture",new Class<?>[]{int.class},TEXTURE0);oldTexture=get(0x8069);saved=true;
                gl("glEnable",BLEND);gl("glDisable",DEPTH_TEST);gl("glDisable",CULL_FACE);gl("glDisable",SCISSOR_TEST);
                call(gl11,"glBlendFunc",new Class<?>[]{int.class,int.class},SRC_ALPHA,ONE_MINUS_SRC_ALPHA);
                call(gl20,"glUseProgram",new Class<?>[]{int.class},program);call(gl30,"glBindVertexArray",new Class<?>[]{int.class},vao);
                call(gl15,"glBindBuffer",new Class<?>[]{int.class,int.class},ARRAY_BUFFER,vbo);
                call(gl20,"glEnableVertexAttribArray",new Class<?>[]{int.class},0);call(gl20,"glEnableVertexAttribArray",new Class<?>[]{int.class},1);
                call(gl20,"glVertexAttribPointer",new Class<?>[]{int.class,int.class,int.class,boolean.class,int.class,long.class},0,2,FLOAT,false,16,0L);
                call(gl20,"glVertexAttribPointer",new Class<?>[]{int.class,int.class,int.class,boolean.class,int.class,long.class},1,2,FLOAT,false,16,8L);
                call(gl20,"glUniform2f",new Class<?>[]{int.class,float.class,float.class},viewportLoc,(float)width,(float)height);
                call(gl20,"glUniform1i",new Class<?>[]{int.class,int.class},samplerLoc,0);
                call(gl11,"glBindTexture",new Class<?>[]{int.class,int.class},TEXTURE_2D,texture);
                paint(cursor(window),click);
            } finally {
                if(saved){
                    call(gl11,"glBindTexture",new Class<?>[]{int.class,int.class},TEXTURE_2D,oldTexture);call(gl13,"glActiveTexture",new Class<?>[]{int.class},oldActive);
                    call(gl30,"glBindVertexArray",new Class<?>[]{int.class},oldVao);call(gl15,"glBindBuffer",new Class<?>[]{int.class,int.class},ARRAY_BUFFER,oldBuffer);
                    call(gl20,"glUseProgram",new Class<?>[]{int.class},oldProgram);
                    call(gl14,"glBlendFuncSeparate",new Class<?>[]{int.class,int.class,int.class,int.class},oldSrcRgb,oldDstRgb,oldSrcA,oldDstA);
                    setEnabled(BLEND,blend);setEnabled(DEPTH_TEST,depth);setEnabled(CULL_FACE,cull);setEnabled(SCISSOR_TEST,scissor);
                }
            }
        } catch(Throwable e){ failed=true;System.err.println("[Astren] Native GUI disabled: "+e); if(menu)try{cursorMode(window,previousCursor);}catch(Throwable ignored){} }
    }
}
