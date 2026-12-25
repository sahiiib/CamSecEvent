// Read-only shell UI snapshot. No input, settings writes, network or app data access.
// Reflection keeps the build independent of an Android SDK installation.
import java.lang.reflect.*;
import java.util.*;
final class NodeSnapshot {
  static int count;
  static Object call(Object o,String name) throws Exception {return o.getClass().getMethod(name).invoke(o);}
  static String esc(Object o) {return o==null?"":o.toString().replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace("\"","&quot;").replace("\n","&#10;").replace("\r","&#13;");}
  static void attr(StringBuilder out,String key,Object value) {out.append(' ').append(key).append("=\"").append(esc(value)).append('"');}
  static void node(Object n,StringBuilder out,int depth) throws Exception {
    if(n==null)return;
    if(!Boolean.TRUE.equals(call(n,"refresh")))throw new IllegalStateException("stale_node");
    if(++count>10000||depth>100)throw new IllegalStateException("snapshot_limit");
    out.append("<node");
    String[][] attrs={{"text","getText"},{"content-desc","getContentDescription"},{"resource-id","getViewIdResourceName"},{"class","getClassName"},{"package","getPackageName"},{"clickable","isClickable"},{"enabled","isEnabled"},{"selected","isSelected"},{"checked","isChecked"},{"scrollable","isScrollable"},{"visible-to-user","isVisibleToUser"}};
    for(String[] a:attrs)attr(out,a[0],call(n,a[1]));
    attr(out,"actions",call(n,"getActions"));
    Object collection=call(n,"getCollectionInfo");
    if(collection!=null) {
        attr(out,"collection-rows",call(collection,"getRowCount"));
        attr(out,"collection-columns",call(collection,"getColumnCount"));
    }
    Class<?> rectClass=Class.forName("android.graphics.Rect");Object rect=rectClass.getConstructor().newInstance();
    n.getClass().getMethod("getBoundsInScreen",rectClass).invoke(n,rect);
    attr(out,"bounds","["+rectClass.getField("left").getInt(rect)+","+rectClass.getField("top").getInt(rect)+"]["+rectClass.getField("right").getInt(rect)+","+rectClass.getField("bottom").getInt(rect)+"]");
    out.append('>');int children=(Integer)call(n,"getChildCount");
    for(int i=0;i<children;i++)node(n.getClass().getMethod("getChild",int.class).invoke(n,i),out,depth+1);
    out.append("</node>");
  }
}
