/** Persistent, read-only UIAutomator window reader. No input, APK, settings or network. */
public final class SnapshotTest extends com.android.uiautomator.testrunner.UiAutomatorTestCase {
    static void write(String path,String value) throws Exception {
        java.io.File file=new java.io.File(path);
        if(!file.createNewFile())throw new IllegalStateException("output_exists");
        file.setReadable(false,false);file.setWritable(false,false);
        file.setReadable(true,true);file.setWritable(true,true);
        try(java.io.FileOutputStream stream=new java.io.FileOutputStream(file)) {
            stream.write(value.getBytes(java.nio.charset.StandardCharsets.UTF_8));stream.getFD().sync();
        }
    }
    public void testServe() throws Exception {
        Object params=getClass().getMethod("getParams").invoke(this);
        String token=(String)params.getClass().getMethod("getString",String.class).invoke(params,"session");
        if(token==null||!token.matches("[a-f0-9]{32}"))throw new IllegalArgumentException("invalid_session");
        String prefix="/data/local/tmp/camsecevent-"+token;
        Object device=getClass().getMethod("getUiDevice").invoke(this);
        java.lang.reflect.Method bridgeMethod=device.getClass().getDeclaredMethod("getAutomatorBridge");
        bridgeMethod.setAccessible(true);Object bridge=bridgeMethod.invoke(device);
        java.lang.reflect.Field field=null;
        for(Class<?> c=bridge.getClass();c!=null;c=c.getSuperclass()) {
            try {field=c.getDeclaredField("mUiAutomation");break;}catch(NoSuchFieldException ignored){}
        }
        if(field==null)throw new IllegalStateException("unsupported_runner");
        field.setAccessible(true);Object automation=field.get(bridge);
        Object info=NodeSnapshot.call(automation,"getServiceInfo");
        java.lang.reflect.Field flags=info.getClass().getField("flags");
        flags.setInt(info,flags.getInt(info)|0x40|0x10|0x2);
        automation.getClass().getMethod("setServiceInfo",info.getClass()).invoke(automation,info);
        Thread.sleep(2500);write(prefix+".ready","ready");
        long deadline=System.nanoTime()+7200000000000L;
        java.io.File request=new java.io.File(prefix+".request");
        try {
            while(System.nanoTime()<deadline) {
                if(!request.isFile()){Thread.sleep(100);continue;}
                String command=new String(java.nio.file.Files.readAllBytes(request.toPath()),java.nio.charset.StandardCharsets.UTF_8).trim();
                request.delete();if(command.equals("STOP"))break;
                if(!command.matches("[a-f0-9]{32}"))throw new IllegalArgumentException("invalid_request");
                String output=prefix+"-"+command+".xml";
                try {
                    automation.getClass().getMethod("clearCache").invoke(automation);
                    StringBuilder out=new StringBuilder("<hierarchy>");NodeSnapshot.count=0;
                    for(Object window:(java.util.List<?>)NodeSnapshot.call(automation,"getWindows")) {
                        Object root=NodeSnapshot.call(window,"getRoot");if(root==null)continue;
                        if(!Boolean.TRUE.equals(NodeSnapshot.call(root,"refresh")))continue;
                        String pkg=String.valueOf(NodeSnapshot.call(root,"getPackageName"));
                        if(!pkg.equals("com.lumiunited.aqarahome.play")&&!pkg.equals("com.android.intentresolver"))continue;
                        NodeSnapshot.node(root,out,0);
                    }
                    out.append("</hierarchy>");
                    if(NodeSnapshot.count==0||out.length()>2097152)throw new IllegalStateException("snapshot_unavailable");
                    write(output+".part",out.toString());
                    if(!new java.io.File(output+".part").renameTo(new java.io.File(output)))throw new IllegalStateException("snapshot_publish_failed");
                } catch(Exception error) {write(output+".error","snapshot_failed");}
            }
        } finally {request.delete();new java.io.File(prefix+".ready").delete();}
    }
}
