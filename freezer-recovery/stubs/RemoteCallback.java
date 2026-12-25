package android.os;
public class RemoteCallback {
    public interface OnResultListener { void onResult(Bundle b); }
    private final OnResultListener listener;
    public RemoteCallback(OnResultListener listener) { this.listener = listener; }
    public void sendResult(Bundle b) { listener.onResult(b); }
}
