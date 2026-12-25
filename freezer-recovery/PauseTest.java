package com.android.server.am;

import android.os.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

// 宿主只模拟生命周期和计数，不读取任何实际应用数据。
class PauseTest implements IBinder {
    private volatile DeathRecipient listener;
    private String mode;
    private final CachedAppOptimizer optimizer = new CachedAppOptimizer();
    private final AtomicInteger calls = new AtomicInteger();
    private final Bundle payload = new Bundle();

    public void linkToDeath(DeathRecipient r, int flags) throws RemoteException {
        if ("dead".equals(mode)) throw new RemoteException();
        if ("broken".equals(mode)) throw new IllegalArgumentException();
        listener = r;
        if ("race".equals(mode)) r.binderDied();
    }
    public boolean unlinkToDeath(DeathRecipient r, int flags) {
        if (listener != r) throw new java.util.NoSuchElementException();
        listener = null;
        return true;
    }
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    private MarblePause make() {
        return new MarblePause(optimizer, new RemoteCallback(result -> {
            check(result == payload);
            calls.incrementAndGet();
            if ("send".equals(mode)) throw new IllegalStateException();
        }), () -> "local".equals(mode) ? null : this);
    }
    private void exercise(String scenario) {
        mode = scenario;
        Handler.stopped = mode.equals("stopped");
        optimizer.reject = mode.equals("reject");
        optimizer.count = 2;
        MarblePause p = make();
        try { p.begin(); check(!mode.equals("broken")); }
        catch (IllegalArgumentException e) { check(mode.equals("broken")); }
        switch (mode) {
            case "timeout": case "local":
                check(optimizer.count == 3 && Handler.queue.size() == 1);
                Handler.queue.get(0).run(); break;
            case "death": case "shutdown":
                Handler.stopped = mode.equals("shutdown");
                listener.binderDied(); break;
            case "result": case "send":
                try { p.onResult(payload); check(!mode.equals("send")); }
                catch (IllegalStateException e) { check(mode.equals("send")); }
                break;
            case "failure": p.run(); break;
        }
        check(optimizer.count == 2 && Handler.queue.isEmpty() && listener == null);
        p.onResult(payload); p.onResult(payload); p.run(); p.binderDied();
        check(calls.get() == 1 && optimizer.count == 2 && optimizer.released == (optimizer.reject ? 0 : 1));
        Handler.stopped = false;
    }
    private void concurrent(ExecutorService executor) throws Exception {
        optimizer.count = 1;
        var p = make(); p.begin();
        var start = new CountDownLatch(1);
        var results = new java.util.ArrayList<Future<?>>();
        for (Runnable task : new Runnable[]{p, p::binderDied, () -> p.onResult(payload), () -> p.onResult(payload)}) {
            results.add(executor.submit(() -> { start.await(); task.run(); return null; }));
        }
        start.countDown();
        for (var result : results) result.get(3, TimeUnit.SECONDS);
        check(calls.get() == 1 && optimizer.released == 1 && optimizer.count == 1);
        check(listener == null && Handler.queue.isEmpty());
    }
    public static void main(String[] args) throws Exception {
        for (String name : new String[]{"timeout", "local", "death", "shutdown", "result", "send", "failure",
                "reject", "race", "stopped", "dead", "broken"}) new PauseTest().exercise(name);
        var executor = Executors.newFixedThreadPool(4);
        try { for (int i = 0; i < 1000; i++) new PauseTest().concurrent(executor); }
        finally { executor.shutdownNow(); }
    }
}
