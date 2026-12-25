package com.android.server.am;
class CachedAppOptimizer {
    int count, released;
    boolean reject;
    public synchronized boolean enableFreezer(boolean resume) {
        if (resume) { released++; if (--count < 0) throw new AssertionError(); }
        else if (reject) return false;
        else count++;
        return true;
    }
}
