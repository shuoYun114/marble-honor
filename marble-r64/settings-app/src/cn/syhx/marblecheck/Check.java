package cn.syhx.marblecheck;

import android.app.Activity;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.nfc.NfcAdapter;
import android.os.Bundle;
import android.provider.Settings;
import android.se.omapi.*;
import android.widget.*;

public class Check extends Activity {
    private static final String NEAR = "com.hihonor.nearby";
    private LinearLayout page;
    private TextView share, se, gallery, report;
    private SEService service;

    private TextView line(String title, int size) {
        TextView text = new TextView(this);
        text.setText(title);
        text.setTextSize(size);
        text.setTextIsSelectable(true);
        text.setPadding(0, 16, 0, 16);
        page.addView(text);
        return text;
    }

    private void button(String title, Intent intent) {
        Button button = new Button(this);
        button.setText(title);
        if (intent.resolveActivity(getPackageManager()) == null) {
            button.setEnabled(false);
            button.setText(title + " · 不可用");
        }
        button.setOnClickListener(v -> {
            try {
                startActivity(intent);
            } catch (ActivityNotFoundException | SecurityException e) {
                Toast.makeText(this, "系统未开放该入口，请从设置打开", Toast.LENGTH_LONG).show();
            }
        });
        page.addView(button);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        ScrollView scroll = new ScrollView(this);
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        int pad = Math.round(20 * getResources().getDisplayMetrics().density);
        page.setPadding(pad, pad, pad, pad);
        scroll.addView(page);
        scroll.setFitsSystemWindows(true);
        setContentView(scroll);
        Button back = new Button(this);
        back.setText("返回");
        back.setOnClickListener(v -> finish());
        page.addView(back);
        line("小米钱包", 24);
        se = line("", 16);
        line("请在原厂卡包内登录并查看交通卡、门卡和钥匙。此页不读取账号或卡片，也不发起交易。", 14);
        button("打开小米卡包", new Intent("com.miui.tsmclient.action.ENTER_TSMCLIENT")
                .setPackage("com.miui.tsmclient"));
        button("小米账号与同步", new Intent("android.settings.XIAOMI_ACCOUNT_SYNC_SETTINGS")
                .setPackage("com.xiaomi.account"));
        button("打开 NFC 设置", new Intent(Settings.ACTION_NFC_SETTINGS));
        button("选择默认付款应用", new Intent(Settings.ACTION_NFC_PAYMENT_SETTINGS));
        line("荣耀互传", 24);
        share = line("", 16);
        button("打开荣耀附近设备授权", new Intent("com.hihonor.nearby.action.PemRequestAction").setPackage(NEAR));
        button("查看附近服务设置", new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + NEAR)));
        line("相册与编辑", 24);
        gallery = line("", 16);
        Intent photos = getPackageManager().getLaunchIntentForPackage("com.miui.gallery");
        if (photos != null) button("打开相册", photos);
        line("本地错误报告", 24);
        report = line("可选取系统生成的错误报告 ZIP 或日志，只显示匹配次数。报告可能包含历史记录。", 15);
        Button pick = new Button(this);
        pick.setText("本机分析报告");
        pick.setOnClickListener(v -> startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), 1));
        page.addView(pick);
        line("读卡器可见不代表卡片已同步。日志只在本机统计。", 14);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != 1 || result != RESULT_OK || data == null || data.getData() == null) return;
        report.setText("正在本机分析…");
        new Thread(() -> {
            try (java.io.InputStream in = getContentResolver().openInputStream(data.getData())) {
                String summary = in == null ? "文件不可读" : Report.scan(in);
                runOnUiThread(() -> report.setText(summary));
            } catch (java.io.IOException | SecurityException e) {
                runOnUiThread(() -> report.setText("无法读取，请选择系统错误报告 ZIP 或文本日志"));
            }
        }).start();
    }

    private String status(String pkg) {
        try {
            return getPackageManager().getApplicationInfo(pkg, 0).enabled ? "已启用" : "已停用";
        } catch (PackageManager.NameNotFoundException e) {
            return "未找到";
        }
    }

    @Override public void onResume() {
        super.onResume();
        PackageManager pm = getPackageManager();
        String[] names = {"BLUETOOTH_CONNECT", "BLUETOOTH_SCAN", "BLUETOOTH_ADVERTISE", "NEARBY_WIFI_DEVICES"};
        String[] labels = {"蓝牙连接", "蓝牙扫描", "蓝牙广播", "附近 Wi-Fi"};
        String missing = "";
        for (int i = 0; i < names.length; i++)
            if (pm.checkPermission("android.permission." + names[i], NEAR) != PackageManager.PERMISSION_GRANTED)
                missing += " " + labels[i];
        WifiManager wifi = getSystemService(WifiManager.class);
        share.setText("互传 " + status("com.hihonor.android.instantshare") + " · 附近服务 " + status(NEAR)
                + "\nWi-Fi " + (wifi != null && wifi.isWifiEnabled() ? "打开" : "关闭")
                + " · Wi-Fi 直连" + (pm.hasSystemFeature(PackageManager.FEATURE_WIFI_DIRECT) ? "已声明" : "未声明")
                + "\n" + (missing.isEmpty() ? "四项附近设备权限已就绪" : "缺少权限" + missing));
        Intent edit = new Intent(Intent.ACTION_EDIT).setType("image/*").setPackage("com.miui.mediaeditor");
        gallery.setText("相册 " + status("com.miui.gallery") + " · 编辑器 " + status("com.miui.mediaeditor")
                + "\n编辑器接口" + (pm.checkPermission("com.miui.mediaeditor.api.PROVIDER", "com.miui.gallery") == 0 ? "已授权" : "未授权")
                + " · 外部编辑入口" + (edit.resolveActivity(pm) == null ? "未找到" : "已注册"));
        NfcAdapter adapter = NfcAdapter.getDefaultAdapter(this);
        String tsm = "com.miui.tsmclient";
        String element = "com.android.se";
        String permission = "com.miui.permission.ACCESS_ESE";
        String access;
        try {
            String owner = pm.getPermissionInfo(permission, 0).packageName;
            pm.getPackageInfo(tsm, 0);
            access = "权限提供方 " + owner + "\n卡服务 ACCESS_ESE "
                    + (pm.checkPermission(permission, tsm) == PackageManager.PERMISSION_GRANTED ? "已授权" : "未授权");
        } catch (PackageManager.NameNotFoundException unavailable) {
            access = "未找到 ACCESS_ESE 声明或卡服务，无法判断授权";
        }
        int match = pm.checkSignatures(element, tsm);
        String signer = match == PackageManager.SIGNATURE_MATCH ? "一致"
                : match == PackageManager.SIGNATURE_NO_MATCH ? "不同" : "未知";
        String header = "钱包 " + status("com.mipay.wallet") + " · 小米账号 " + status("com.xiaomi.account")
                + "\n安全元件服务 " + status(element) + " · 与卡服务签名" + signer
                + "\n" + access + "\n卡服务 " + status(tsm) + " · NFC "
                + (adapter == null ? "不可用" : adapter.isEnabled() ? "打开" : "关闭") + "\n";
        se.setText(header + "正在连接安全元件服务…");
        service = new SEService(this, getMainExecutor(), () -> {
            if (service == null || !service.isConnected()) return;
            String state = "未发现内置读卡器";
            try {
                for (Reader reader : service.getReaders()) {
                    if ("eSE".equals(reader.getName()) || "eSE1".equals(reader.getName()))
                        state = reader.getName() + (reader.isSecureElementPresent() ? " 已就绪" : " 未就绪");
                }
            } catch (IllegalStateException | SecurityException e) {
                state = "无法查询读卡器 · " + e.getClass().getSimpleName();
            }
            se.setText(header + state);
        });
        SEService current = service;
        se.postDelayed(() -> {
            if (service == current && !current.isConnected()) se.setText(header + "安全元件服务未连接");
        }, 5000);
    }

    @Override public void onPause() {
        if (service != null) service.shutdown();
        service = null;
        super.onPause();
    }
}
