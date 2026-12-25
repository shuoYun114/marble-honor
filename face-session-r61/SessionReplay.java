import java.util.ArrayDeque;

class SessionReplay {
    static class RemoteFailure extends Exception {}

    static class Hal {
        boolean active = true;
        boolean returnNull;
        boolean failClose;
        int closes;
        int starts;
        int generation = 1;

        void close() throws RemoteFailure {
            closes++;
            if (failClose) throw new RemoteFailure();
            active = false;
        }

        int create() throws RemoteFailure {
            starts++;
            if (active) throw new IllegalStateException("Item already exists");
            if (returnNull) return 0;
            active = true;
            return ++generation;
        }
    }

    static class Framework {
        final Hal hal = new Hal();
        final ArrayDeque<Runnable> handler = new ArrayDeque<>();
        final ArrayDeque<String> pending = new ArrayDeque<>();
        int session = 1;
        int aborted;
        int finished;
        boolean stopping;
        boolean switching;

        void error(int owner, boolean closeOld) {
            if (owner != session || stopping) return;
            if (closeOld) {
                try {
                    hal.close();
                    handler.add(() -> closed(owner));
                } catch (RemoteFailure | RuntimeException ignored) {
                    // 与 DEX 的固定警告分支一致，允许错误通知继续。
                }
            }
            session = 0;
        }

        void closed(int owner) {
            if (session == owner && stopping) {
                session = 0;
                stopping = false;
            }
        }

        void schedule(String operation, boolean guards, boolean abort) {
            pending.add(operation);
            advance(guards, abort);
        }

        void advance(boolean guards, boolean abort) {
            if (switching || pending.isEmpty()) return;
            if (session != 0) {
                pending.remove();
                finished++;
                return;
            }
            switching = true;
            boolean success;
            try {
                session = hal.create();
                success = session != 0;
            } catch (RemoteFailure | RuntimeException failure) {
                if (!guards && failure instanceof RuntimeException) throw (RuntimeException) failure;
                success = false;
            }
            final boolean opened = success;
            handler.add(() -> {
                switching = false;
                if (!opened && abort) {
                    pending.remove();
                    aborted++;
                }
                advance(guards, abort);
            });
        }

        void drain() {
            for (int i = 0; i < 8 && !handler.isEmpty(); i++) handler.remove().run();
            assert handler.isEmpty() : "同一队首不断重新发起会话创建";
        }
    }

    public static void main(String[] args) throws Exception {
        // 0ms 开始录入，6ms 预览，9ms HAL 报错，15ms 框架收尾，
        // 16ms postEnroll 排入撤销挑战，17ms 旧版创建会话抛出未受检异常。
        var original = new Framework();
        original.error(1, false);
        try {
            original.schedule("撤销挑战", false, false);
            throw new AssertionError("旧路径应抛出异常");
        } catch (IllegalStateException failure) {
            assert failure.getMessage().equals("Item already exists");
            assert original.hal.active && original.hal.closes == 0;
        }

        var fixed = new Framework();
        fixed.error(1, true);
        assert !fixed.hal.active && fixed.hal.closes == 1;
        fixed.schedule("撤销挑战", true, true);
        fixed.drain();
        assert fixed.session == 2 && fixed.finished == 1 && fixed.hal.starts == 1;
        fixed.stopping = true;
        fixed.error(2, true);
        fixed.closed(1);
        assert fixed.stopping && fixed.session == 2 && fixed.hal.closes == 1;
        fixed.hal.close();
        fixed.closed(2);
        assert !fixed.stopping && fixed.session == 0;

        var closeFailure = new Framework();
        closeFailure.hal.failClose = true;
        closeFailure.error(1, true);
        closeFailure.schedule("撤销挑战", true, true);
        closeFailure.schedule("后续请求", true, true);
        closeFailure.drain();
        assert closeFailure.aborted == 2 && closeFailure.hal.starts == 2 && closeFailure.pending.isEmpty();

        var empty = new Framework();
        empty.error(1, true);
        empty.hal.returnNull = true;
        empty.schedule("撤销挑战", true, true);
        empty.drain();
        assert empty.session == 0 && empty.aborted == 1 && empty.hal.starts == 1;

        var retry = new Framework();
        retry.error(1, false);
        retry.schedule("撤销挑战", true, false);
        try {
            retry.drain();
            throw new IllegalStateException("撤回队首补丁后应重复调度");
        } catch (AssertionError expected) {
            assert retry.hal.starts == 9 && retry.aborted == 0;
        }
        System.out.println("Java 回放通过，覆盖 17ms 旧版崩溃、关闭旧会话、迟到确认、关闭失败、空会话和队列推进");
    }
}
