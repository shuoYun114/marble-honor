package android.os;
public class CancellationSignal {
    private boolean cancelled; public boolean isCanceled() { return cancelled; } public void cancel() { cancelled = true; }
}
