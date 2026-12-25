package android.view;

public class KeyEvent {
    public static final int ACTION_DOWN = 0;
    public final int action, code;
    public KeyEvent(int action, int code) { this.action = action; this.code = code; }
}
