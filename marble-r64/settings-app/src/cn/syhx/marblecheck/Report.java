package cn.syhx.marblecheck;

import java.io.*;
import java.util.zip.*;

final class Report {
    static String scan(InputStream input) throws IOException {
        BufferedInputStream in = new BufferedInputStream(input);
        in.mark(2);
        boolean zip = in.read() == 'P' && in.read() == 'K';
        in.reset();
        if (zip) {
            ZipInputStream archive = new ZipInputStream(in);
            ZipEntry e;
            do {
                e = archive.getNextEntry();
                if (e == null) return "未找到系统错误报告正文";
            } while (!e.getName().matches("(^|.*/)bugreport-[^/]+[.]txt"));
            input = archive;
        } else input = in;
        BufferedReader lines = new BufferedReader(new InputStreamReader(input, "UTF-8"));
        String[] events = {"Using system reader eSE", "no nfc ee reader presented",
                "service not connected to system", "openBasicChannel is not allowed",
                "data too small returned from se when getting cplc", "no channel has been opened",
                "Failed to start hn interface manager", "ANR in com.hihonor.nearby",
                "ANR in com.hihonor.android.instantshare", "Route adapter unavailable",
                "SecurityException: Exception in setUpChannelAccess", "openDefaultChannel failed",
                "check privileged application: com.miui.tsmclient",
                "NoSuchFieldException: No field mFactory2 in class Lcom/android/internal/policy/PhoneLayoutInflater;",
                "Caused by: java.lang.NoSuchMethodException: Method getOrCreateActivityResourcesStructLocked",
                "Process: com.android.se,", "Process: com.miui.mediaeditor,",
                "Process: com.miui.mediaeditor:photo_editor,", "sync Ese failed", "failed to get cplc",
                "PgedBinder not init for checkWaitingBinder"};
        String[] labels = {"钱包已选 eSE 别名", "钱包未发现读卡器", "连接安全元件中断",
                "系统拒绝基本通道", "安全载体返回数据过短", "读卡通道未打开",
                "荣耀无线扩展启动失败", "附近服务无响应", "互传无响应", "钱包路由适配未加载",
                "安全元件通道访问检查异常", "默认通道打开失败", "小米服务检查卡服务权限",
                "界面加载器找不到 mFactory2", "编辑器资源方法缺失", "安全元件进程异常记录",
                "编辑器主进程异常记录", "外部编辑进程异常记录", "卡片同步失败", "安全载体读取失败",
                "冻结服务未连接"};
        int[] counts = new int[events.length];
        int p2p = 0;
        String s;
        while ((s = lines.readLine()) != null) {
            for (int i = 0; i < events.length; i++) if (s.contains(events[i])) counts[i]++;
            if ((s.contains("WifiP2p") || s.contains("P2pLink")) &&
                    (s.contains("failed") || s.contains("denied") || s.contains("not supported"))) p2p++;
        }
        String result = "";
        for (int i = 0; i < counts.length; i++)
            if (counts[i] > 0) result += labels[i] + " × " + counts[i] + "\n";
        if (p2p > 0) result += "直连异常记录 × " + p2p;
        return result.isEmpty() ? "没有匹配记录，无法据此判断是否正常" : result.trim();
    }
}
