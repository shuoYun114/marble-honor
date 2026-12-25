package android.system;

import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.Semaphore;

// 用阻塞队列代替内核通知。生产代码仍对同一个文件描述符定位、读取。
public final class Os {
    public static final LinkedBlockingQueue<Short> signals = new LinkedBlockingQueue<>();
    public static final Semaphore waiting = new Semaphore(0);
    public static java.io.FileDescriptor opened;
    public static int poll(StructPollfd[] fds, int timeout) throws ErrnoException {
        assert timeout == -1 && fds.length == 1 && fds[0].events == OsConstants.POLLPRI;
        if (opened == null || !opened.valid()) opened = fds[0].fd;
        assert opened == fds[0].fd && opened.valid();
        waiting.release();
        try {
            short result = signals.take();
            if (result < 0) throw new ErrnoException(-result);
            fds[0].revents = result;
            return 1;
        } catch (InterruptedException failure) {
            throw new AssertionError(failure);
        }
    }
}
