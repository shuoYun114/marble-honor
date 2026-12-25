package cn.syhx.marblehook.settings;

import cn.syhx.marblehook.Scope;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentResolver;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;

import java.io.IOException;
import android.content.DialogInterface;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.provider.Settings;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * MarbleHook 框架设置：纯 Android SDK 实现的卡片式开关面板 + 通用第三方 Xposed 模块管理。
 */
public class MainActivity extends Activity {
    private static final String MODULES_DIR = "/system/etc/marblehook/modules.d";
    private static final String STATUS_PROPERTY = "cn.syhx.marblehook.status";

    private static final String GROUP_PERF = "性能与显示";
    private static final String GROUP_CORE = "安装兼容性";
    private static final String GROUP_SYS = "系统增强与兼容";

    /** 单个开关的静态描述。 */
    private static final class ToggleSpec {
        final String group;
        final String key;
        final String title;
        final String desc;
        final boolean defaultOn;
        final boolean needsRestart;
        final boolean available;

        ToggleSpec(String group, String key, String title, String desc,
                   boolean defaultOn, boolean needsRestart) {
            this(group, key, title, desc, defaultOn, needsRestart, true);
        }

        ToggleSpec(String group, String key, String title, String desc,
                   boolean defaultOn, boolean needsRestart, boolean available) {
            this.group = group;
            this.key = key;
            this.title = title;
            this.desc = desc;
            this.defaultOn = defaultOn;
            this.needsRestart = needsRestart;
            this.available = available;
        }
    }

    private static final ToggleSpec[] SPECS = new ToggleSpec[] {
            new ToggleSpec(GROUP_PERF, "marble_hook_global_120hz",
                    "全局 120Hz 高刷",
                    "屏蔽应用主动锁定 60/90Hz 降帧，保留系统手动刷新率设置",
                    false, true),
            new ToggleSpec(GROUP_PERF, "marble_hook_disable_thermal",
                    "去除系统温控限制",
                    "屏蔽系统显示温控降亮度/降刷（默认均衡温控档，保留硬件过温保护）",
                    false, true),
            new ToggleSpec(GROUP_CORE, "marble_hook_core_patch_downgrade",
                    "允许降级安装",
                    "允许同签名低版本覆盖高版本",
                    true, false),
            new ToggleSpec(GROUP_CORE, "marble_hook_core_patch_authcreak",
                    "忽略签名不一致",
                    "系统仍要求覆盖安装的签名匹配",
                    false, false, false),
            new ToggleSpec(GROUP_CORE, "marble_hook_core_patch_digest_creak",
                    "禁用 APK 签名校验",
                    "系统仍校验 APK 签名与完整性",
                    false, false, false),
            new ToggleSpec(GROUP_SYS, "marble_hook_disable_flag_secure",
                    "解除禁止截屏限制",
                    "受保护页面仍遵循系统截屏与录屏限制",
                    false, false, false),
            new ToggleSpec(GROUP_SYS, "marble_hook_honor_lbs",
                    "荣耀天气与定位修复",
                    "仅对荣耀定位服务定向启用兼容",
                    true, true),
            new ToggleSpec(GROUP_SYS, "syhx_tsm_power_shortcut",
                    "小米卡包双击电源键快捷刷卡",
                    "亮屏/熄屏双击电源键直达换卡页（开启后优先于系统双击手电筒）",
                    false, false),
    };

    private final Map<String, Switch> switches = new LinkedHashMap<String, Switch>();

    private ContentResolver resolver;
    private TextView performance;
    private LinearLayout installedModules;
    private volatile int scanGeneration;
    private final Map<String, ModuleArchive> archives = new java.util.concurrent.ConcurrentHashMap<>();
    private final Map<String, JSONObject> registrations = new LinkedHashMap<>();
    private final ArrayList<File> builtinApks = new ArrayList<>();
    private TextView statusBadge;
    private TextView statusDetail;
    private LinearLayout moduleContainer;
    private TextView modulesEmpty;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        resolver = getContentResolver();
        setContentView(buildUi());
    }

    private final android.content.BroadcastReceiver packagesChanged = new android.content.BroadcastReceiver() {
        @Override public void onReceive(android.content.Context context, android.content.Intent intent) {
            if (intent.getData() != null) {
                String pkg = intent.getData().getSchemeSpecificPart();
                if (pkg != null) archives.remove(pkg);
            }
            scanInstalledModules();
        }
    };

    @Override protected void onStart() {
        super.onStart();
        android.content.IntentFilter filter = new android.content.IntentFilter();
        filter.addAction(android.content.Intent.ACTION_PACKAGE_ADDED);
        filter.addAction(android.content.Intent.ACTION_PACKAGE_REMOVED);
        filter.addAction(android.content.Intent.ACTION_PACKAGE_CHANGED);
        filter.addDataScheme("package");
        registerReceiver(packagesChanged, filter);
    }

    @Override protected void onStop() {
        unregisterReceiver(packagesChanged);
        scanGeneration++;
        super.onStop();
    }

    @Override protected void onResume() {
        super.onResume();
        refreshAll();
    }

    // ------------------------------------------------------------------
    // 尺寸与样式工具
    // ------------------------------------------------------------------

    private int dp(float value) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value,
                getResources().getDisplayMetrics()));
    }

    private GradientDrawable rounded(int color, float radiusDp, int strokeColor) {
        GradientDrawable d = new GradientDrawable();
        d.setShape(GradientDrawable.RECTANGLE);
        d.setColor(color);
        d.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) {
            d.setStroke(Math.max(1, dp(1)), strokeColor);
        }
        return d;
    }

    private LinearLayout createCard() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(rounded(getColor(R.color.card_background), 22f,
                getColor(R.color.card_stroke)));
        card.setPadding(dp(18), dp(16), dp(18), dp(16));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);
        card.setLayoutParams(lp);
        card.setElevation(dp(1));
        return card;
    }

    private TextView createText(String text, float sizeSp, int colorRes, boolean bold) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp);
        tv.setTextColor(getColor(colorRes));
        if (bold) {
            tv.setTypeface(Typeface.create(Typeface.DEFAULT, Typeface.BOLD));
        }
        tv.setLineSpacing(0f, 1.15f);
        return tv;
    }

    // ------------------------------------------------------------------
    // UI 构建
    // ------------------------------------------------------------------

    private View buildUi() {
        int pageBg = getColor(R.color.page_background);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(pageBg);
        scroll.setFillViewport(true);
        scroll.setFitsSystemWindows(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), dp(20), dp(16), dp(28));

        // 标题区
        TextView title = createText(getString(R.string.app_name), 26f,
                R.color.text_primary, true);
        root.addView(title);
        TextView subtitle = createText(getString(R.string.app_subtitle), 13f,
                R.color.text_secondary, false);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(4);
        root.addView(subtitle, subLp);

        Button checks = createActionButton("卡包、互传和相册检查", false);
        checks.setOnClickListener(v -> startActivity(new android.content.Intent(this, cn.syhx.marblecheck.Check.class)));
        root.addView(checks);

        // 运行状态卡片
        root.addView(buildStatusCard());

        performance = createText("", 15f, R.color.text_primary, true);
        performance.setPadding(dp(6), dp(16), dp(6), dp(4));
        root.addView(performance);
        Button balanced = createActionButton("恢复智能刷新与系统温控", false);
        balanced.setOnClickListener(v -> {
            boolean ok = Settings.Secure.putInt(resolver, "hw_screen_freq", 2)
                    && Settings.Global.putInt(resolver, "marble_hook_global_120hz", 0)
                    && Settings.Global.putInt(resolver, "marble_hook_disable_thermal", 0);
            refreshSwitches();
            Toast.makeText(this, ok ? "已选择智能刷新，恢复系统温控" : "部分设置未生效，请核对开关",
                    Toast.LENGTH_LONG).show();
        });
        root.addView(balanced);

        // 分组卡片
        String currentGroup = null;
        LinearLayout currentCard = null;
        for (ToggleSpec spec : SPECS) {
            if (!spec.group.equals(currentGroup)) {
                currentGroup = spec.group;
                TextView header = createText(currentGroup, 14f, R.color.text_secondary, true);
                LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT);
                hlp.leftMargin = dp(6);
                hlp.topMargin = dp(22);
                root.addView(header, hlp);
                currentCard = createCard();
                currentCard.setPadding(dp(18), dp(4), dp(18), dp(4));
                root.addView(currentCard);
            }
            if (currentCard.getChildCount() > 0) {
                currentCard.addView(buildDivider());
            }
            currentCard.addView(buildToggleRow(spec));
        }

        scroll.addView(root);
        return scroll;
    }

    private View buildDivider() {
        View divider = new View(this);
        divider.setBackgroundColor(getColor(R.color.divider));
        divider.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, dp(1))));
        return divider;
    }

    private View buildStatusCard() {
        LinearLayout card = createCard();

        LinearLayout headerRow = new LinearLayout(this);
        headerRow.setOrientation(LinearLayout.HORIZONTAL);
        headerRow.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = createText(getString(R.string.status_title), 17f,
                R.color.text_primary, true);
        LinearLayout.LayoutParams titleLp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        headerRow.addView(title, titleLp);

        statusBadge = createText("", 12f, R.color.badge_inactive_fg, true);
        statusBadge.setPadding(dp(12), dp(5), dp(12), dp(5));
        headerRow.addView(statusBadge);
        card.addView(headerRow);

        statusDetail = createText("", 12f, R.color.text_secondary, false);
        LinearLayout.LayoutParams detailLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        detailLp.topMargin = dp(8);
        card.addView(statusDetail, detailLp);

        View divider = buildDivider();
        LinearLayout.LayoutParams divLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, Math.max(1, dp(1)));
        divLp.topMargin = dp(14);
        card.addView(divider, divLp);

        TextView modulesTitle = createText(getString(R.string.modules_title), 14f,
                R.color.text_primary, true);
        LinearLayout.LayoutParams mtLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mtLp.topMargin = dp(14);
        card.addView(modulesTitle, mtLp);

        modulesEmpty = createText(getString(R.string.modules_empty), 12f,
                R.color.text_secondary, false);
        LinearLayout.LayoutParams meLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        meLp.topMargin = dp(8);
        card.addView(modulesEmpty, meLp);

        moduleContainer = new LinearLayout(this);
        moduleContainer.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams mcLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        mcLp.topMargin = dp(4);
        card.addView(moduleContainer, mcLp);

        installedModules = new LinearLayout(this);
        installedModules.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams imLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        imLp.topMargin = dp(14);
        card.addView(installedModules, imLp);

        // 按钮行
        LinearLayout buttonRow = new LinearLayout(this);
        buttonRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams brLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        brLp.topMargin = dp(16);
        card.addView(buttonRow, brLp);

        Button refreshBtn = createActionButton(getString(R.string.btn_refresh), false);
        refreshBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                archives.clear();
                refreshAll();
                Toast.makeText(MainActivity.this, R.string.refresh_done,
                        Toast.LENGTH_SHORT).show();
            }
        });
        LinearLayout.LayoutParams b1Lp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        b1Lp.rightMargin = dp(6);
        buttonRow.addView(refreshBtn, b1Lp);

        Button resetBtn = createActionButton(getString(R.string.btn_reset), true);
        resetBtn.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                confirmReset();
            }
        });
        LinearLayout.LayoutParams b2Lp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        b2Lp.leftMargin = dp(6);
        buttonRow.addView(resetBtn, b2Lp);

        return card;
    }

    private Button createActionButton(String label, boolean filled) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f);
        button.setMinHeight(0);
        button.setMinimumHeight(0);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setPadding(dp(12), dp(10), dp(12), dp(10));
        button.setStateListAnimator(null);
        if (filled) {
            button.setBackground(rounded(getColor(R.color.accent), 14f, 0));
            button.setTextColor(0xFFFFFFFF);
            button.setTypeface(Typeface.create(Typeface.DEFAULT, Typeface.BOLD));
        } else {
            button.setBackground(rounded(getColor(R.color.module_chip_bg), 14f,
                    getColor(R.color.card_stroke)));
            button.setTextColor(getColor(R.color.text_primary));
        }
        return button;
    }

    private View buildToggleRow(final ToggleSpec spec) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(14), 0, dp(14));

        LinearLayout textColumn = new LinearLayout(this);
        textColumn.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams colLp = new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        colLp.rightMargin = dp(12);

        TextView title = createText(spec.title, 16f, R.color.text_primary, true);
        textColumn.addView(title);

        TextView desc = createText(spec.desc, 12f, R.color.text_secondary, false);
        LinearLayout.LayoutParams descLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        descLp.topMargin = dp(3);
        textColumn.addView(desc, descLp);

        int tipId = spec.available
                ? (spec.needsRestart ? R.string.restart_tip : R.string.instant_tip)
                : R.string.unavailable_tip;
        String tipText = getString(tipId);
        TextView tip = createText("· " + tipText, 11f, R.color.tip_text, false);
        LinearLayout.LayoutParams tipLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tipLp.topMargin = dp(4);
        textColumn.addView(tip, tipLp);

        row.addView(textColumn, colLp);

        final Switch toggle = new Switch(this);
        toggle.setShowText(false);
        toggle.setText("");
        toggle.setMinWidth(dp(52));
        toggle.setThumbTintList(buildSwitchTints(getColor(R.color.switch_thumb_on),
                getColor(R.color.switch_thumb_on)));
        toggle.setTrackTintList(buildSwitchTints(getColor(R.color.switch_track_on),
                getColor(R.color.switch_track_off)));
        toggle.setEnabled(spec.available);
        toggle.setChecked(readToggle(spec));
        toggle.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                if (!writeToggle(spec, isChecked)) {
                    buttonView.setOnCheckedChangeListener(null);
                    buttonView.setChecked(!isChecked);
                    buttonView.setOnCheckedChangeListener(this);
                }
            }
        });

        row.addView(toggle);
        switches.put(spec.key, toggle);
        return row;
    }

    private ColorStateList buildSwitchTints(int checkedColor, int uncheckedColor) {
        return new ColorStateList(
                new int[][] {
                        new int[] {android.R.attr.state_checked},
                        new int[] {-android.R.attr.state_checked}
                },
                new int[] {checkedColor, uncheckedColor});
    }

    // ------------------------------------------------------------------
    // 开关与第三方模块配置读写
    // ------------------------------------------------------------------

    private Map<String, Scope.UserModuleConfig> loadUserModuleConfigs() {
        try {
            return Scope.parseUserConfig(Settings.Global.getString(resolver, Scope.USER_MODULES_KEY));
        } catch (Throwable ignored) {
            return new LinkedHashMap<>();
        }
    }

    private boolean saveUserModuleConfig(String modPkg, Scope.UserModuleConfig cfg) {
        try {
            Map<String, Scope.UserModuleConfig> all = loadUserModuleConfigs();
            if (cfg == null || (!cfg.enabled && cfg.scopes.isEmpty())) {
                all.remove(modPkg);
            } else {
                all.put(modPkg, cfg);
            }
            String encoded = Scope.encodeUserConfig(all);
            boolean ok = Settings.Global.putString(resolver, Scope.USER_MODULES_KEY, encoded);
            String readback = Settings.Global.getString(resolver, Scope.USER_MODULES_KEY);
            return ok && encoded.equals(readback);
        } catch (Throwable t) {
            return false;
        }
    }

    private boolean readToggle(ToggleSpec spec) {
        if (!spec.available) {
            return false;
        }
        try {
            int value = Settings.Global.getInt(resolver, spec.key, spec.defaultOn ? 1 : 0);
            return value != 0;
        } catch (Throwable t) {
            return spec.defaultOn;
        }
    }

    private boolean writeToggle(ToggleSpec spec, boolean enable) {
        if (!spec.available) {
            return false;
        }
        boolean previous = readToggle(spec);
        try {
            boolean ok = Settings.Global.putInt(resolver, spec.key, enable ? 1 : 0);
            if (!ok) {
                toastWriteFailure(spec, "系统拒绝写入 Settings.Global");
                return false;
            }
            return true;
        } catch (SecurityException se) {
            toastWriteFailure(spec, "缺少 WRITE_SECURE_SETTINGS 权限");
            rollbackValue(spec, previous);
            return false;
        } catch (Throwable t) {
            toastWriteFailure(spec, String.valueOf(t.getMessage() != null
                    ? t.getMessage() : t.getClass().getSimpleName()));
            rollbackValue(spec, previous);
            return false;
        }
    }

    private void rollbackValue(ToggleSpec spec, boolean previous) {
        try {
            Settings.Global.putInt(resolver, spec.key, previous ? 1 : 0);
        } catch (Throwable ignored) {
        }
    }

    private void toastWriteFailure(ToggleSpec spec, String reason) {
        String message = getString(R.string.write_failed, reason);
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    // ------------------------------------------------------------------
    // 状态刷新
    // ------------------------------------------------------------------

    private void refreshAll() {
        refreshStatusCard();
        refreshSwitches();
        scanInstalledModules();
    }

    private void refreshSwitches() {
        updatePerformance();
        for (Map.Entry<String, Switch> entry : switches.entrySet()) {
            ToggleSpec spec = null;
            for (ToggleSpec candidate : SPECS) {
                if (candidate.key.equals(entry.getKey())) {
                    spec = candidate;
                    break;
                }
            }
            if (spec == null) {
                continue;
            }
            Switch sw = entry.getValue();
            sw.setOnCheckedChangeListener(null);
            sw.setChecked(readToggle(spec));
            final ToggleSpec boundSpec = spec;
            sw.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
                @Override
                public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                    if (!writeToggle(boundSpec, isChecked)) {
                        buttonView.setOnCheckedChangeListener(null);
                        buttonView.setChecked(!isChecked);
                        buttonView.setOnCheckedChangeListener(this);
                    }
                    updatePerformance();
                }
            });
        }
    }

    private void updatePerformance() {
        boolean high = readToggle(SPECS[0]);
        boolean thermal = readToggle(SPECS[1]);
        boolean smart = Settings.Secure.getInt(resolver, "hw_screen_freq", -1) == 2;
        performance.setText("已保存配置 · " + (high ? "全局高刷" : smart ? "智能刷新" : "跟随系统刷新率")
                + " · " + (thermal ? "解除显示温控限制" : "系统温控"));
    }

    private void scanInstalledModules() {
        int generation = ++scanGeneration;
        installedModules.removeAllViews();
        installedModules.addView(createText("第三方 Xposed 模块（通用加载）", 15f, R.color.text_primary, true));
        TextView progress = createText("正在读取已安装模块和推荐作用域…", 13f, R.color.text_secondary, false);
        installedModules.addView(progress);
        PackageManager pm = getPackageManager();
        Map<String, JSONObject> configs = new LinkedHashMap<>(registrations);
        ArrayList<File> builtins = new ArrayList<>(builtinApks);
        Map<String, Scope.UserModuleConfig> userConfigs = loadUserModuleConfigs();
        new Thread(() -> {
            ArrayList<Runnable> rows = new ArrayList<>();
            for (ApplicationInfo app : pm.getInstalledApplications(PackageManager.GET_META_DATA)) {
                if (generation != scanGeneration) return;
                String pkg = app.packageName;
                if (app.publicSourceDir == null) continue;
                ModuleArchive module = archives.get(pkg);
                if (module == null || !module.source.equals(app.publicSourceDir)
                        || !Arrays.equals(module.splits, app.splitPublicSourceDirs)) {
                    module = new ModuleArchive();
                    module.source = app.publicSourceDir;
                    module.splits = app.splitPublicSourceDirs;
                    module.legacy = app.metaData != null && app.metaData.getBoolean("xposedmodule", false);
                    try {
                        module.read(module.source);
                        if (module.splits != null) for (String path : module.splits) module.read(path);
                        Object value = app.metaData == null ? null : app.metaData.get("xposedscope");
                        if (value instanceof Integer) {
                            android.content.res.Resources res = pm.getResourcesForApplication(app);
                            int id = (Integer) value;
                            if ("array".equals(res.getResourceTypeName(id))) {
                                for (String target : res.getStringArray(id)) module.addScope(target);
                            } else module.addScope(res.getString(id));
                        } else if (value instanceof String) module.addScope((String) value);
                    } catch (android.content.res.Resources.NotFoundException badScope) {
                        // A malformed recommendation must not hide a valid module.
                    } catch (IOException | PackageManager.NameNotFoundException | SecurityException removed) {
                        continue;
                    }
                    archives.put(pkg, module);
                }
                if (!module.legacy && !module.modern) continue;
                File installed = new File(app.publicSourceDir);
                JSONObject config = configs.get(pkg);
                Set<String> allowed = new LinkedHashSet<>();
                try {
                    boolean duplicate = false;
                    for (File file : builtins) if (Scope.sameApk(installed, file)) { duplicate = true; break; }
                    if (duplicate) continue;
                    if (config != null && app.enabled && (module.splits == null || module.splits.length == 0)
                            && Scope.sameApk(installed, new File(config.getString("dex")))) {
                        JSONArray scopes = config.getJSONArray("scopes");
                        for (int i = 0; i < scopes.length(); i++) {
                            String target = scopes.getString(i);
                            if (!"android".equals(target) && !"*".equals(target)) allowed.add(target);
                        }
                    }
                } catch (IOException | org.json.JSONException | SecurityException missing) {
                    allowed.clear();
                }
                String label = app.loadLabel(pm).toString();
                android.content.Intent preferences = new android.content.Intent(android.content.Intent.ACTION_MAIN)
                        .addCategory("de.robv.android.xposed.category.MODULE_SETTINGS").setPackage(pkg);
                boolean hasPreferences = app.enabled && preferences.resolveActivity(pm) != null;
                boolean registered = !allowed.isEmpty();
                boolean hasJavaEntries = !module.entries.isEmpty();
                Set<String> targets = registered ? allowed : module.scopes;
                Scope.UserModuleConfig ucfg = userConfigs.get(pkg);
                String stateLabel;
                if (!app.enabled) {
                    stateLabel = "已停用";
                } else if (registered) {
                    stateLabel = "系统已登记";
                } else if (!hasJavaEntries) {
                    stateLabel = "无 Java 入口（需外部框架）";
                } else if (ucfg != null && ucfg.enabled && !ucfg.scopes.isEmpty()) {
                    stateLabel = "已启用 · 作用域 " + ucfg.scopes.size() + " 个";
                } else if (ucfg != null && !ucfg.scopes.isEmpty()) {
                    stateLabel = "未启用 · 已选 " + ucfg.scopes.size() + " 个";
                } else {
                    stateLabel = "未启用";
                }
                String detail = pkg + (module.modern ? " · 现代 Xposed" : " · 传统 Xposed") + " · " + stateLabel;
                final boolean canLoadGeneric = app.enabled && !registered && hasJavaEntries;
                rows.add(() -> moduleCard(installedModules, label + (app.enabled ? "" : " · 已停用"), detail,
                        () -> showScopes(label, pkg, targets, !registered, canLoadGeneric,
                                hasPreferences ? preferences : null)));
            }
            runOnUiThread(() -> {
                if (generation != scanGeneration || isDestroyed()) return;
                progress.setText(rows.isEmpty() ? "没有检测到已安装的第三方模块" : "已发现 " + rows.size() + " 个模块（点击启用并勾选作用域）");
                for (Runnable row : rows) row.run();
            });
        }, "ModuleScan").start();
    }

    private void openModulePage(android.content.Intent intent) {
        try {
            startActivity(intent);
        } catch (android.content.ActivityNotFoundException | SecurityException unavailable) {
            Toast.makeText(this, "入口不可用，请刷新模块列表", Toast.LENGTH_SHORT).show();
            scanInstalledModules();
        }
    }

    private void addScopeSwitch(LinearLayout parent, String id, String pkg, boolean defaultOn, String label) {
        String key = Scope.key(id, pkg);
        Switch control = new Switch(this);
        control.setText(label);
        control.setTextSize(13);
        control.setMinHeight(dp(48));
        control.setChecked(Settings.Global.getInt(resolver, key, defaultOn ? 1 : 0) != 0);
        control.setOnClickListener(v -> {
            boolean on = control.isChecked();
            int requested = on ? 1 : 0;
            if (!Settings.Global.putInt(resolver, key, requested)
                    || Settings.Global.getInt(resolver, key, -1) != requested) {
                control.setChecked(!on);
                Toast.makeText(this, "作用域保存失败", Toast.LENGTH_SHORT).show();
            } else {
                Toast.makeText(this, "目标进程下次启动时生效", Toast.LENGTH_SHORT).show();
            }
        });
        parent.addView(control);
    }

    private void refreshStatusCard() {
        boolean bridgeActive = false;
        String summary = "";
        try {
            bridgeActive = MarbleHookStatusBridge.isHookActive();
            String raw = MarbleHookStatusBridge.getActiveSummary();
            summary = raw == null ? "" : raw.trim();
        } catch (Throwable ignored) {
            bridgeActive = false;
            summary = "";
        }

        String property = "";
        try {
            String rawProp = System.getProperty(STATUS_PROPERTY, "");
            property = rawProp == null ? "" : rawProp.trim();
        } catch (Throwable ignored) {
            property = "";
        }

        boolean active = bridgeActive;
        statusBadge.setText(getString(active ? R.string.status_active : R.string.status_inactive));
        statusBadge.setTextColor(getColor(active
                ? R.color.badge_active_fg : R.color.badge_inactive_fg));
        statusBadge.setBackground(rounded(getColor(active
                ? R.color.badge_active_bg : R.color.badge_inactive_bg), 12f, 0));

        StringBuilder detail = new StringBuilder();
        if (!TextUtils.isEmpty(summary)) {
            detail.append("当前设置进程 · ").append(summary);
        }
        if (!TextUtils.isEmpty(property) && !property.equals(summary)) {
            if (detail.length() > 0) {
                detail.append('\n');
            }
            detail.append("状态属性：").append(property);
        }
        if (detail.length() == 0) {
            detail.append(getString(R.string.status_hint));
        }
        statusDetail.setText(detail.toString());

        refreshModuleList();
    }

    private void refreshModuleList() {
        moduleContainer.removeAllViews();
        registrations.clear();
        builtinApks.clear();
        File[] files = new File(MODULES_DIR).listFiles(f -> f.isFile() && f.getName().endsWith(".json"));
        if (files != null) {
            Arrays.sort(files);
            for (File file : files) {
                try {
                    JSONObject json = new JSONObject(readSmallFile(file));
                    if (!json.optBoolean("enabled", true)) continue;
                    String id = json.getString("id");
                    String path = json.getString("dex");
                    if (!path.startsWith("/system/framework/marblehook/") || path.contains("..")
                            || !new File(path).isFile()) continue;
                    if (!json.optBoolean("defaultScope", true)) {
                        registrations.put(id, json);
                        continue;
                    }
                    builtinApks.add(new File(path));
                    JSONArray array = json.getJSONArray("scopes");
                    Set<String> targets = new LinkedHashSet<>();
                    for (int i = 0; i < array.length(); i++) targets.add(array.getString(i));
                    moduleCard(moduleContainer, id, getString(R.string.module_scopes, targets.size()),
                            () -> showScopes(id, id, targets, false, false, null));
                } catch (Exception error) {
                    moduleContainer.addView(createText(file.getName() + " · " + getString(R.string.module_bad_json),
                            13f, R.color.text_secondary, false));
                }
            }
        }
        modulesEmpty.setVisibility(moduleContainer.getChildCount() == 0 ? View.VISIBLE : View.GONE);
    }

    private void moduleCard(LinearLayout parent, String name, String description, Runnable open) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(rounded(getColor(R.color.module_chip_bg), 14f, 0));
        card.setPadding(dp(16), dp(14), dp(16), dp(14));
        card.addView(createText(name + "   ›", 16f, R.color.text_primary, true));
        card.addView(createText(description, 12f, R.color.text_secondary, false));
        card.setOnClickListener(v -> open.run());
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, dp(8), 0, dp(6));
        parent.addView(card, lp);
    }

    private void showScopes(String name, String id, Set<String> targets, boolean external,
                            boolean genericLoadable, android.content.Intent preferences) {
        android.app.Dialog page = new android.app.Dialog(this, R.style.MarbleHookSettingsTheme);
        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setFitsSystemWindows(true);
        body.setPadding(dp(18), dp(16), dp(18), dp(12));
        TextView back = createText("←  返回", 16f, R.color.accent, true);
        back.setMinHeight(dp(48));
        back.setGravity(Gravity.CENTER_VERTICAL);
        back.setOnClickListener(v -> {
            page.dismiss();
            scanInstalledModules();
        });
        body.addView(back);
        body.addView(createText(name, 23f, R.color.text_primary, true));
        String subtitleText;
        if (!external) {
            subtitleText = "内置模块作用域 · 重新打开目标进程后生效";
        } else if (genericLoadable) {
            subtitleText = "通用第三方 Xposed 模块 · 开启并勾选目标应用后，重启对应应用生效（勾选系统框架需重启手机）";
        } else {
            subtitleText = "该模块没有传统 Java 入口或已停用，当前暂不支持由内置运行时加载。";
        }
        body.addView(createText(subtitleText, 13f, R.color.text_secondary, false));

        if (preferences != null) {
            Button options = createActionButton("模块设置", false);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = dp(8);
            options.setOnClickListener(v -> openModulePage(preferences));
            body.addView(options, lp);
        }

        PackageManager pm = getPackageManager();
        if (external) {
            android.content.Intent manager = pm.getLaunchIntentForPackage("org.lsposed.manager");
            if (manager != null) {
                Button launch = createActionButton("打开 LSPosed 管理器", false);
                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
                lp.topMargin = dp(8);
                launch.setOnClickListener(v -> openModulePage(manager));
                body.addView(launch, lp);
            }

            Map<String, Scope.UserModuleConfig> allCfg = loadUserModuleConfigs();
            Scope.UserModuleConfig current = allCfg.get(id);
            if (current == null) current = new Scope.UserModuleConfig();
            final Scope.UserModuleConfig modCfg = current;

            Switch enableSwitch = new Switch(this);
            enableSwitch.setText("启用此模块");
            enableSwitch.setTextSize(15f);
            enableSwitch.setMinHeight(dp(48));
            enableSwitch.setEnabled(genericLoadable);
            enableSwitch.setChecked(genericLoadable && modCfg.enabled);
            enableSwitch.setOnClickListener(v -> {
                boolean requested = enableSwitch.isChecked();
                modCfg.enabled = requested;
                if (!saveUserModuleConfig(id, modCfg)) {
                    modCfg.enabled = !requested;
                    enableSwitch.setChecked(!requested);
                    Toast.makeText(this, "模块状态保存失败", Toast.LENGTH_SHORT).show();
                } else if (requested && modCfg.scopes.isEmpty()) {
                    Toast.makeText(this, "已启用，请在下方勾选至少一个目标应用", Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, requested ? "已启用，重启目标应用后生效" : "已关闭，重启目标应用后生效",
                            Toast.LENGTH_SHORT).show();
                }
            });
            body.addView(enableSwitch);

            if (targets.isEmpty()) body.addView(createText("模块未声明推荐作用域，可在下方自由勾选目标应用", 12f, R.color.text_secondary, false));
            android.widget.EditText search = new android.widget.EditText(this);
            search.setHint("搜索应用名称或包名（输入 android 可选系统框架）");
            search.setSingleLine(true);
            body.addView(search);
            android.widget.ListView list = new android.widget.ListView(this);
            body.addView(list, new LinearLayout.LayoutParams(-1, 0, 1f));
            ArrayList<String> all = new ArrayList<>(), visible = new ArrayList<>();
            android.widget.ArrayAdapter<String> adapter = new android.widget.ArrayAdapter<>(this,
                    android.R.layout.simple_list_item_multiple_choice, visible);
            list.setChoiceMode(android.widget.ListView.CHOICE_MODE_MULTIPLE);
            list.setAdapter(adapter);
            list.setEnabled(genericLoadable);
            list.setOnItemClickListener((parent, row, pos, ignored) -> {
                if (!genericLoadable) return;
                String item = visible.get(pos);
                String targetPkg = item.substring(item.lastIndexOf('\n') + 1);
                boolean checked = list.isItemChecked(pos);
                if (checked) modCfg.scopes.add(targetPkg);
                else modCfg.scopes.remove(targetPkg);
                if (!saveUserModuleConfig(id, modCfg)) {
                    if (checked) modCfg.scopes.remove(targetPkg);
                    else modCfg.scopes.add(targetPkg);
                    list.setItemChecked(pos, !checked);
                    Toast.makeText(this, "作用域保存失败", Toast.LENGTH_SHORT).show();
                } else if ("android".equals(targetPkg)) {
                    Toast.makeText(this, "系统框架作用域已保存，重启手机后生效", Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, "作用域已保存，重启目标应用后生效", Toast.LENGTH_SHORT).show();
                }
            });
            Runnable filter = () -> {
                String query = search.getText().toString().trim().toLowerCase(Locale.ROOT);
                visible.clear();
                list.clearChoices();
                for (String item : all) if (item.toLowerCase(Locale.ROOT).contains(query)) visible.add(item);
                adapter.notifyDataSetChanged();
                for (int i = 0; i < visible.size(); i++) {
                    String item = visible.get(i);
                    String targetPkg = item.substring(item.lastIndexOf('\n') + 1);
                    if (modCfg.scopes.contains(targetPkg)) list.setItemChecked(i, true);
                }
            };
            search.addTextChangedListener(new android.text.TextWatcher() {
                public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
                public void onTextChanged(CharSequence s, int start, int before, int count) {}
                public void afterTextChanged(android.text.Editable text) { filter.run(); }
            });
            new Thread(() -> {
                ArrayList<String> labels = new ArrayList<>();
                boolean recSystem = targets.contains("android");
                labels.add((recSystem ? "★ 推荐  " : "") + "系统框架（需重启手机）\nandroid");
                for (ApplicationInfo app : pm.getInstalledApplications(0)) {
                    String pkg = app.packageName;
                    if ("android".equals(pkg)) continue;
                    labels.add((targets.contains(pkg) ? "★ 推荐  " : "") + app.loadLabel(pm) + "\n" + pkg);
                }
                labels.sort((a, b) -> {
                    String pa = a.substring(a.lastIndexOf('\n') + 1);
                    String pb = b.substring(b.lastIndexOf('\n') + 1);
                    boolean ca = modCfg.scopes.contains(pa), cb = modCfg.scopes.contains(pb);
                    if (ca != cb) return ca ? -1 : 1;
                    boolean ra = a.startsWith("★ "), rb = b.startsWith("★ ");
                    if (ra != rb) return ra ? -1 : 1;
                    return a.compareTo(b);
                });
                runOnUiThread(() -> { if (page.isShowing()) { all.addAll(labels); filter.run(); } });
            }, "ScopeList").start();
        } else {
            ScrollView scroll = new ScrollView(this);
            LinearLayout rows = new LinearLayout(this);
            rows.setOrientation(LinearLayout.VERTICAL);
            scroll.addView(rows);
            body.addView(scroll);
            for (String pkg : targets) {
                if (Scope.fixed(id, pkg)) {
                    rows.addView(createText("android".equals(pkg) ? "Android 系统服务 · 启动时加载，固定作用域"
                            : "安全元件服务 · 固定开启，避免跨用户通知导致服务反复退出",
                            13f, R.color.text_secondary, false));
                    continue;
                }
                String label = pkg;
                try { label = pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)) + "\n" + pkg; }
                catch (PackageManager.NameNotFoundException missing) { label += " · 未安装"; }
                addScopeSwitch(rows, id, pkg, !registrations.containsKey(id), label);
            }
        }
        page.setContentView(body);
        page.show();
    }

    private String readSmallFile(File file) throws Exception {
        InputStream in = null;
        try {
            in = new FileInputStream(file);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[4096];
            int read;
            int total = 0;
            while ((read = in.read(buffer)) > 0) {
                total += read;
                if (total > 256 * 1024) {
                    break;
                }
                out.write(buffer, 0, read);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            if (in != null) {
                try {
                    in.close();
                } catch (Throwable ignored) {
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // 恢复默认设置
    // ------------------------------------------------------------------

    private void confirmReset() {
        new AlertDialog.Builder(this)
                .setTitle(R.string.reset_confirm_title)
                .setMessage(R.string.reset_confirm_message)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(android.R.string.ok, new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        applyDefaults();
                    }
                })
                .show();
    }

    private void applyDefaults() {
        java.util.List<String> failures = new ArrayList<String>();
        for (ToggleSpec spec : SPECS) {
            if (!spec.available) {
                continue;
            }
            try {
                boolean ok = Settings.Global.putInt(resolver, spec.key,
                        spec.defaultOn ? 1 : 0);
                if (!ok) {
                    failures.add(spec.title);
                }
            } catch (Throwable t) {
                failures.add(spec.title);
            }
        }
        refreshSwitches();
        if (failures.isEmpty()) {
            Toast.makeText(this, R.string.reset_done, Toast.LENGTH_SHORT).show();
        } else {
            Toast.makeText(this,
                    getString(R.string.reset_partial, TextUtils.join("、", failures)),
                    Toast.LENGTH_LONG).show();
        }
    }
}
