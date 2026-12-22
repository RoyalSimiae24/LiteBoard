package com.royalsimiae.liteboard;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.ViewGroup;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.GridView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class MainActivity extends Activity {

    // colours (match the PC control panel)
    static final int BG = 0xFF121218, CARD = 0xFF1C1C25, CARD2 = 0xFF262632, LINE = 0xFF30303D;
    static final int TXT = 0xFFECECF3, DIM = 0xFF9A9AAE, ACC = 0xFF7C5CFF, OK = 0xFF2FD37A, BAD = 0xFFFF5470;
    static final int PICK_FILES = 41;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService net = Executors.newFixedThreadPool(3);
    private SharedPreferences prefs;
    private Api api;

    // board state
    private JSONObject state;
    private final List<JSONObject> shown = new ArrayList<>();
    private final Map<String, JSONObject> playing = new HashMap<>();
    private boolean polling, running, onBoard;
    private String pendingShareText;
    private Uri pendingShareFile;
    private int failures;

    // board views
    private TextView micBtn, statusLine;
    private EditText search;
    private SoundAdapter adapter;

    // ------------------------------------------------------------------ lifecycle
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        prefs = getSharedPreferences("liteboard", MODE_PRIVATE);
        takeShare(getIntent());
        String host = prefs.getString("host", "");
        if (!host.isEmpty()) {
            api = new Api(host, prefs.getInt("port", 8765), prefs.getString("pin", ""));
            showBoard();
        } else {
            showConnect(null);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        takeShare(intent);
        if (onBoard) handlePendingShare();
    }

    @Override
    protected void onResume() {
        super.onResume();
        running = true;
        ui.post(pollLoop);
    }

    @Override
    protected void onPause() {
        super.onPause();
        running = false;
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        net.shutdownNow();
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        if (onBoard) showBoard();
    }

    // ------------------------------------------------------------------ helpers
    int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    GradientDrawable box(int fill, int stroke, float radius) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(radius));
        if (stroke != 0) g.setStroke(dp(1), stroke);
        return g;
    }

    TextView text(String s, float sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    Button button(String label, int fill, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextColor(fill == CARD2 ? TXT : Color.WHITE);
        b.setTextSize(15);
        b.setBackground(box(fill, fill == CARD2 ? LINE : 0, 12));
        b.setPadding(dp(14), 0, dp(14), 0);
        b.setMinHeight(dp(44));
        b.setMinimumHeight(dp(44));
        b.setStateListAnimator(null);
        b.setOnClickListener(l);
        return b;
    }

    EditText input(String hint, int type) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setHintTextColor(DIM);
        e.setTextColor(TXT);
        e.setTextSize(15);
        e.setSingleLine(true);
        e.setInputType(type);
        e.setBackground(box(CARD, LINE, 12));
        e.setPadding(dp(12), dp(10), dp(12), dp(10));
        return e;
    }

    LinearLayout.LayoutParams lp(int w, int h, float weight) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(w, h, weight);
        p.setMargins(dp(4), dp(4), dp(4), dp(4));
        return p;
    }

    void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_SHORT).show();
    }

    static String fmt(double t) {
        int s = (int) Math.max(0, Math.round(t));
        return String.format(Locale.US, "%d:%02d", s / 60, s % 60);
    }

    interface Call {
        JSONObject run() throws Exception;
    }

    interface Done {
        void ok(JSONObject r);
    }

    /** Runs a network call off the main thread, then reports back on it. */
    void call(Call c, Done done) {
        net.execute(() -> {
            try {
                JSONObject r = c.run();
                ui.post(() -> {
                    if (done != null) done.ok(r);
                });
            } catch (Api.ApiException e) {
                ui.post(() -> {
                    if (e.badPin) showConnect("Wrong PIN. Check LiteBoard on your PC (Settings → Phone remote).");
                    else toast(e.getMessage());
                });
            } catch (Exception e) {
                ui.post(() -> toast("Can't reach your PC"));
            }
        });
    }

    void post(String path, JSONObject body) {
        call(() -> api.post(path, body), r -> poll());
    }

    static JSONObject obj(Object... kv) {
        JSONObject o = new JSONObject();
        try {
            for (int i = 0; i < kv.length; i += 2) o.put((String) kv[i], kv[i + 1]);
        } catch (JSONException ignored) {
        }
        return o;
    }

    // ------------------------------------------------------------------ connect screen
    void showConnect(String message) {
        onBoard = false;
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BG);
        root.setPadding(dp(20), dp(28), dp(20), dp(20));

        TextView title = text("LiteBoard", 28, TXT, true);
        root.addView(title);
        root.addView(text("Connect to your PC", 16, DIM, false));

        if (message != null) {
            TextView m = text(message, 14, BAD, false);
            m.setPadding(0, dp(12), 0, 0);
            root.addView(m);
        }

        TextView found = text("Searching your Wi-Fi…", 14, DIM, false);
        found.setPadding(0, dp(18), 0, dp(6));
        root.addView(found);
        LinearLayout pcs = new LinearLayout(this);
        pcs.setOrientation(LinearLayout.VERTICAL);
        root.addView(pcs);

        TextView manualLbl = text("PC address (filled in when found)", 13, DIM, false);
        manualLbl.setPadding(0, dp(14), 0, 0);
        root.addView(manualLbl);
        EditText hostIn = input("e.g. 192.168.1.20", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        hostIn.setText(prefs.getString("host", ""));
        root.addView(hostIn, lp(-1, -2, 0));

        TextView pinLbl = text("6-digit PIN (shown in LiteBoard on your PC: Settings → Phone remote)", 13, DIM, false);
        pinLbl.setPadding(0, dp(10), 0, 0);
        root.addView(pinLbl);
        EditText pinIn = input("PIN", InputType.TYPE_CLASS_NUMBER);
        pinIn.setText(prefs.getString("pin", ""));
        root.addView(pinIn, lp(-1, -2, 0));

        final int[] port = {prefs.getInt("port", 8765)};
        Button go = button("Connect", ACC, v -> {
            String h = hostIn.getText().toString().trim();
            String p = pinIn.getText().toString().trim();
            int pt = port[0];
            if (h.contains(":")) {
                try {
                    pt = Integer.parseInt(h.substring(h.lastIndexOf(':') + 1));
                    h = h.substring(0, h.lastIndexOf(':'));
                } catch (NumberFormatException ignored) {
                }
            }
            if (h.isEmpty()) {
                toast("Pick your PC or type its address");
                return;
            }
            Api test = new Api(h, pt, p);
            final String fh = h;
            final int fpt = pt;
            call(() -> test.get("state"), r -> {
                prefs.edit().putString("host", fh).putInt("port", fpt).putString("pin", p).apply();
                api = test;
                showBoard();
            });
        });
        LinearLayout.LayoutParams glp = lp(-1, dp(50), 0);
        glp.topMargin = dp(16);
        root.addView(go, glp);

        TextView help = text("Make sure LiteBoard is running on your PC and your phone is on the same Wi-Fi. "
                + "If your PC isn't found, allow LiteBoard through Windows Firewall (Private networks).", 13, DIM, false);
        help.setPadding(0, dp(16), 0, 0);
        root.addView(help);

        Button again = button("Search again", CARD2, null);
        root.addView(again, lp(-2, dp(44), 0));

        Runnable scan = () -> {
            found.setText("Searching your Wi-Fi…");
            pcs.removeAllViews();
            net.execute(() -> {
                WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                WifiManager.MulticastLock lock = null;
                try {
                    if (wm != null) {
                        lock = wm.createMulticastLock("liteboard");
                        lock.acquire();
                    }
                } catch (Exception ignored) {
                }
                List<Api.FoundPc> list = Api.discover(1800);
                if (lock != null && lock.isHeld()) lock.release();
                ui.post(() -> {
                    found.setText(list.isEmpty() ? "No PC found automatically. Type its address below." : "Found:");
                    for (Api.FoundPc pc : list) {
                        Button b = button(pc.name + "  (" + pc.host + ")", CARD2, v -> {
                            hostIn.setText(pc.host);
                            port[0] = pc.port;
                            pinIn.requestFocus();
                        });
                        b.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                        pcs.addView(b, lp(-1, dp(48), 0));
                    }
                    if (list.size() == 1 && hostIn.getText().toString().trim().isEmpty()) {
                        hostIn.setText(list.get(0).host);
                        port[0] = list.get(0).port;
                    }
                });
            });
        };
        again.setOnClickListener(v -> scan.run());
        scan.run();

        ScrollView sv = new ScrollView(this);
        sv.setBackgroundColor(BG);
        sv.setFillViewport(true);
        sv.addView(root);
        setContentView(sv);
    }

    // ------------------------------------------------------------------ board screen
    void showBoard() {
        onBoard = true;
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BG);
        root.setPadding(dp(8), dp(8), dp(8), 0);

        // top bar
        LinearLayout top = new LinearLayout(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = text("LiteBoard", 20, TXT, true);
        title.setPadding(dp(6), 0, 0, 0);
        top.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        micBtn = text("Mic", 14, TXT, true);
        micBtn.setGravity(Gravity.CENTER);
        micBtn.setPadding(dp(12), dp(9), dp(12), dp(9));
        micBtn.setBackground(box(CARD2, LINE, 99));
        micBtn.setOnClickListener(v -> {
            if (state == null) return;
            boolean muted = state.optJSONObject("settings") != null && state.optJSONObject("settings").optBoolean("mic_muted");
            post("settings", obj("mic_muted", !muted));
        });
        top.addView(micBtn, lp(-2, -2, 0));
        Button stop = button("■ Stop", BAD, v -> {
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            post("stopall", new JSONObject());
        });
        top.addView(stop, lp(-2, dp(42), 0));
        Button gear = button("⚙", CARD2, v -> showSettings());
        top.addView(gear, lp(dp(48), dp(42), 0));
        root.addView(top);

        // add row
        LinearLayout add = new LinearLayout(this);
        EditText yt = input("Paste YouTube link", InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        yt.setImeOptions(EditorInfo.IME_ACTION_DONE);
        add.addView(yt, lp(0, -2, 1));
        Runnable addYt = () -> {
            String u = yt.getText().toString().trim();
            if (u.isEmpty()) return;
            addLink(u);
            yt.setText("");
        };
        yt.setOnEditorActionListener((v, id, ev) -> {
            addYt.run();
            return true;
        });
        add.addView(button("Add", ACC, v -> addYt.run()), lp(-2, dp(46), 0));
        add.addView(button("+ File", CARD2, v -> pickFiles()), lp(-2, dp(46), 0));
        root.addView(add);

        search = input("Search sounds", InputType.TYPE_CLASS_TEXT);
        search.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int a, int b, int c) {
            }

            public void onTextChanged(CharSequence s, int a, int b, int c) {
            }

            public void afterTextChanged(Editable e) {
                refreshList();
            }
        });
        root.addView(search, lp(-1, -2, 0));

        statusLine = text("", 13, DIM, false);
        statusLine.setPadding(dp(6), 0, dp(6), 0);
        root.addView(statusLine);

        GridView grid = new GridView(this);
        boolean land = getResources().getConfiguration().orientation == Configuration.ORIENTATION_LANDSCAPE;
        grid.setNumColumns(land ? 4 : 2);
        grid.setHorizontalSpacing(dp(8));
        grid.setVerticalSpacing(dp(8));
        grid.setPadding(dp(4), dp(6), dp(4), dp(12));
        grid.setClipToPadding(false);
        grid.setSelector(new GradientDrawable());
        adapter = new SoundAdapter();
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((p, v, pos, id) -> {
            JSONObject s = adapter.getItem(pos);
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY);
            post("play", obj("id", s.optString("id")));
        });
        grid.setOnItemLongClickListener((p, v, pos, id) -> {
            showEdit(adapter.getItem(pos));
            return true;
        });
        root.addView(grid, new LinearLayout.LayoutParams(-1, 0, 1));

        setContentView(root);
        refreshList();
        poll();
        handlePendingShare();
    }

    // ------------------------------------------------------------------ polling
    private final Runnable pollLoop = new Runnable() {
        @Override
        public void run() {
            if (!running) return;
            if (onBoard) poll();
            ui.postDelayed(this, playing.isEmpty() ? 900 : 500);
        }
    };

    void poll() {
        if (polling || api == null || !onBoard) return;
        polling = true;
        final Api a = api;
        net.execute(() -> {
            try {
                JSONObject s = a.get("state");
                ui.post(() -> {
                    polling = false;
                    failures = 0;
                    state = s;
                    render();
                });
            } catch (Api.ApiException e) {
                ui.post(() -> {
                    polling = false;
                    if (e.badPin) showConnect("Wrong PIN. Check LiteBoard on your PC (Settings → Phone remote).");
                });
            } catch (Exception e) {
                ui.post(() -> {
                    polling = false;
                    failures++;
                    if (statusLine != null && failures >= 2)
                        statusLine.setText("Can't reach LiteBoard on your PC. Is it running, and are you on the same Wi-Fi?");
                });
            }
        });
    }

    void render() {
        if (state == null || !onBoard) return;
        playing.clear();
        JSONArray pl = state.optJSONArray("playing");
        if (pl != null) for (int i = 0; i < pl.length(); i++) {
            JSONObject p = pl.optJSONObject(i);
            if (p != null) playing.put(p.optString("id"), p);
        }
        JSONObject st = state.optJSONObject("settings");
        JSONObject status = state.optJSONObject("status");
        if (st != null && micBtn != null) {
            boolean enabled = st.optBoolean("mic_enabled"), muted = st.optBoolean("mic_muted");
            boolean on = status != null && "on".equals(status.optString("mic"));
            boolean live = enabled && !muted && on;
            micBtn.setText(!enabled ? "Mic off" : muted ? "Mic muted" : on ? "Mic live" : "Mic —");
            micBtn.setTextColor(live ? 0xFF8FF0BB : 0xFFFFB3C1);
            micBtn.setBackground(box(live ? 0xFF173D2A : 0xFF3D1720, live ? 0xFF2A6B49 : 0xFF6B2A39, 99));
        }
        StringBuilder sb = new StringBuilder();
        JSONArray jobs = state.optJSONArray("jobs");
        if (jobs != null) for (int i = 0; i < jobs.length(); i++) {
            JSONObject j = jobs.optJSONObject(i);
            if (j == null) continue;
            String s = j.optString("status");
            if (sb.length() > 0) sb.append('\n');
            sb.append("downloading".equals(s) ? "⏳ Getting audio…" : "done".equals(s) ? "✓ Added" : "✕ " + j.optString("error"));
        }
        if (status != null && !status.optString("error").isEmpty()) {
            if (sb.length() > 0) sb.append('\n');
            sb.append("PC audio: ").append(status.optString("error"));
        }
        statusLine.setText(sb.toString());
        statusLine.setVisibility(sb.length() == 0 ? View.GONE : View.VISIBLE);
        refreshList();
    }

    void refreshList() {
        if (adapter == null) return;
        shown.clear();
        String q = search == null ? "" : search.getText().toString().toLowerCase(Locale.ROOT).trim();
        JSONArray sounds = state == null ? null : state.optJSONArray("sounds");
        if (sounds != null) for (int i = 0; i < sounds.length(); i++) {
            JSONObject s = sounds.optJSONObject(i);
            if (s != null && (q.isEmpty() || s.optString("name").toLowerCase(Locale.ROOT).contains(q))) shown.add(s);
        }
        adapter.notifyDataSetChanged();
    }

    class SoundAdapter extends BaseAdapter {
        @Override
        public int getCount() {
            return shown.size();
        }

        @Override
        public JSONObject getItem(int i) {
            return shown.get(i);
        }

        @Override
        public long getItemId(int i) {
            return i;
        }

        @Override
        public View getView(int i, View convert, ViewGroup parent) {
            LinearLayout tile;
            if (convert instanceof LinearLayout) {
                tile = (LinearLayout) convert;
            } else {
                tile = new LinearLayout(MainActivity.this);
                tile.setOrientation(LinearLayout.VERTICAL);
                tile.setMinimumHeight(dp(92));
                tile.setPadding(dp(12), dp(12), dp(12), dp(8));
                TextView name = text("", 16, TXT, true);
                name.setMaxLines(3);
                tile.addView(name, new LinearLayout.LayoutParams(-1, 0, 1));
                TextView meta = text("", 12, DIM, false);
                tile.addView(meta);
                ProgressBar bar = new ProgressBar(MainActivity.this, null, android.R.attr.progressBarStyleHorizontal);
                bar.setMax(1000);
                bar.setProgressTintList(android.content.res.ColorStateList.valueOf(ACC));
                LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(-1, dp(4));
                blp.topMargin = dp(6);
                tile.addView(bar, blp);
            }
            JSONObject s = shown.get(i);
            JSONObject p = playing.get(s.optString("id"));
            TextView name = (TextView) tile.getChildAt(0);
            TextView meta = (TextView) tile.getChildAt(1);
            ProgressBar bar = (ProgressBar) tile.getChildAt(2);
            name.setText(s.optString("name"));
            String m = s.optBoolean("temp") ? "YT · temp" : "";
            if (p != null) {
                double pos = p.optDouble("pos", 0), dur = p.optDouble("dur", 0);
                m += (m.isEmpty() ? "" : "   ") + fmt(pos) + (dur > 0 ? " / " + fmt(dur) : "");
                bar.setVisibility(View.VISIBLE);
                bar.setProgress(dur > 0 ? (int) Math.min(1000, pos / dur * 1000) : 0);
            } else {
                bar.setVisibility(View.INVISIBLE);
            }
            meta.setText(m);
            meta.setTextColor(s.optBoolean("temp") && p == null ? 0xFFFF9AAC : DIM);
            tile.setBackground(box(p != null ? CARD2 : CARD, p != null ? ACC : LINE, 14));
            return tile;
        }
    }

    // ------------------------------------------------------------------ actions
    static String findUrl(String text) {
        if (text == null) return null;
        Matcher m = Pattern.compile("https?://\\S+").matcher(text);
        return m.find() ? m.group() : null;
    }

    void addLink(String raw) {
        String url = findUrl(raw);
        if (url == null) url = raw.startsWith("www.") || raw.contains("youtu") ? "https://" + raw : null;
        if (url == null) {
            toast("That doesn't look like a link");
            return;
        }
        int start = 0;
        try {
            Uri u = Uri.parse(url);
            String t = u.getQueryParameter("t");
            if (t == null) t = u.getQueryParameter("start");
            if (t != null) start = Integer.parseInt(t.replaceAll("[^0-9]", ""));
        } catch (Exception ignored) {
        }
        post("youtube", obj("url", url, "start", start));
        toast("Getting audio on your PC…");
    }

    void takeShare(Intent i) {
        if (i == null || !Intent.ACTION_SEND.equals(i.getAction())) return;
        String type = i.getType() == null ? "" : i.getType();
        if (type.startsWith("text/")) {
            pendingShareText = i.getStringExtra(Intent.EXTRA_TEXT);
        } else {
            pendingShareFile = i.getParcelableExtra(Intent.EXTRA_STREAM);
        }
        i.setAction(Intent.ACTION_MAIN); // don't handle it twice
    }

    void handlePendingShare() {
        if (api == null) return;
        if (pendingShareText != null) {
            String t = pendingShareText;
            pendingShareText = null;
            addLink(t);
        }
        if (pendingShareFile != null) {
            Uri u = pendingShareFile;
            pendingShareFile = null;
            List<Uri> l = new ArrayList<>();
            l.add(u);
            uploadAll(l);
        }
    }

    void pickFiles() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"audio/*", "video/*"});
        i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(i, PICK_FILES);
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (req != PICK_FILES || res != RESULT_OK || data == null) return;
        List<Uri> uris = new ArrayList<>();
        if (data.getClipData() != null) {
            for (int k = 0; k < data.getClipData().getItemCount(); k++) uris.add(data.getClipData().getItemAt(k).getUri());
        } else if (data.getData() != null) {
            uris.add(data.getData());
        }
        uploadAll(uris);
    }

    void uploadAll(List<Uri> uris) {
        if (uris.isEmpty()) return;
        toast("Uploading " + uris.size() + (uris.size() == 1 ? " file…" : " files…"));
        final Api a = api;
        net.execute(() -> {
            int ok = 0;
            String err = null;
            for (Uri u : uris) {
                String name = "sound.mp3";
                long size = -1;
                try (Cursor c = getContentResolver().query(u, null, null, null, null)) {
                    if (c != null && c.moveToFirst()) {
                        int ni = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                        int si = c.getColumnIndex(OpenableColumns.SIZE);
                        if (ni >= 0 && !c.isNull(ni)) name = c.getString(ni);
                        if (si >= 0 && !c.isNull(si)) size = c.getLong(si);
                    }
                } catch (Exception ignored) {
                }
                File tmp = null;
                try {
                    InputStream in = getContentResolver().openInputStream(u);
                    if (in == null) throw new Exception("can't open file");
                    if (size <= 0) { // unknown size: copy to cache first so we know it
                        tmp = File.createTempFile("up", ".bin", getCacheDir());
                        OutputStream o = new FileOutputStream(tmp);
                        byte[] buf = new byte[65536];
                        int n;
                        while ((n = in.read(buf)) > 0) o.write(buf, 0, n);
                        o.close();
                        in.close();
                        size = tmp.length();
                        in = new FileInputStream(tmp);
                    }
                    a.upload(name, in, size);
                    ok++;
                } catch (Exception e) {
                    err = name + ": " + e.getMessage();
                } finally {
                    if (tmp != null) //noinspection ResultOfMethodCallIgnored
                        tmp.delete();
                }
            }
            final int fok = ok;
            final String ferr = err;
            ui.post(() -> {
                toast(ferr != null ? ferr : "Uploaded " + fok);
                poll();
            });
        });
    }

    // ------------------------------------------------------------------ dialogs
    SeekBar slider(LinearLayout parent, String label, double value, double max, SliderDone done) {
        TextView t = text(label, 14, DIM, false);
        t.setPadding(0, dp(12), 0, 0);
        parent.addView(t);
        SeekBar s = new SeekBar(this);
        s.setMax((int) Math.round(max * 100));
        s.setProgress((int) Math.round(value * 100));
        s.setProgressTintList(android.content.res.ColorStateList.valueOf(ACC));
        s.setThumbTintList(android.content.res.ColorStateList.valueOf(ACC));
        t.setText(label + "  " + s.getProgress() + "%");
        s.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onProgressChanged(SeekBar b, int p, boolean u) {
                t.setText(label + "  " + p + "%");
            }

            public void onStartTrackingTouch(SeekBar b) {
            }

            public void onStopTrackingTouch(SeekBar b) {
                done.set(b.getProgress() / 100.0);
            }
        });
        parent.addView(s, lp(-1, dp(36), 0));
        return s;
    }

    interface SliderDone {
        void set(double v);
    }

    Switch toggle(LinearLayout parent, String label, boolean on, String key) {
        Switch sw = new Switch(this);
        sw.setText(label);
        sw.setTextColor(TXT);
        sw.setTextSize(15);
        sw.setChecked(on);
        sw.setPadding(0, dp(10), 0, dp(10));
        sw.setOnCheckedChangeListener((b, c) -> post("settings", obj(key, c)));
        parent.addView(sw, new LinearLayout.LayoutParams(-1, -2));
        return sw;
    }

    LinearLayout dialogBody() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(20), dp(8), dp(20), dp(8));
        return l;
    }

    AlertDialog dialog(String title, View body) {
        ScrollView sv = new ScrollView(this);
        sv.addView(body);
        AlertDialog d = new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setTitle(title).setView(sv).setPositiveButton("Done", null).create();
        d.show();
        return d;
    }

    void showEdit(JSONObject s) {
        String id = s.optString("id");
        LinearLayout b = dialogBody();
        b.addView(text("Name", 14, DIM, false));
        EditText name = input("Name", InputType.TYPE_CLASS_TEXT);
        name.setText(s.optString("name"));
        b.addView(name, lp(-1, -2, 0));
        slider(b, "Volume", s.optDouble("gain", 1), 2, v -> post("sound/update", obj("id", id, "gain", v)));
        if (!s.optString("hotkey").isEmpty())
            b.addView(text("PC hotkey: " + s.optString("hotkey"), 13, DIM, false));
        LinearLayout row = new LinearLayout(this);
        row.addView(button("▶ Test", CARD2, v -> post("play", obj("id", id))), lp(0, dp(44), 1));
        if (s.optBoolean("temp"))
            row.addView(button("Keep", ACC, v -> {
                post("sound/keep", obj("id", id));
                toast("Saved permanently");
            }), lp(0, dp(44), 1));
        b.addView(row);
        AlertDialog d = dialog("Edit sound", b);
        Button del = button("Delete sound", BAD, v -> new AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                .setMessage("Delete \"" + s.optString("name") + "\"?")
                .setPositiveButton("Delete", (x, y) -> {
                    post("sound/delete", obj("id", id));
                    d.dismiss();
                })
                .setNegativeButton("Cancel", null).show());
        LinearLayout.LayoutParams dl = lp(-1, dp(44), 0);
        dl.topMargin = dp(14);
        b.addView(del, dl);
        d.setOnDismissListener(x -> {
            String n = name.getText().toString().trim();
            if (!n.isEmpty() && !n.equals(s.optString("name"))) post("sound/update", obj("id", id, "name", n));
        });
    }

    void showSettings() {
        JSONObject st = state == null ? null : state.optJSONObject("settings");
        if (st == null) {
            toast("Not connected yet");
            return;
        }
        LinearLayout b = dialogBody();
        TextView pc = text("Connected to " + api.host + ":" + api.port, 13, DIM, false);
        b.addView(pc);
        slider(b, "Sounds volume (what friends hear)", st.optDouble("sounds_to_mic", 0.7), 2,
                v -> post("settings", obj("sounds_to_mic", v)));
        slider(b, "Sounds volume (your headphones)", st.optDouble("sounds_to_monitor", 0.5), 2,
                v -> post("settings", obj("sounds_to_monitor", v)));
        slider(b, "Mic volume", st.optDouble("mic_gain", 1), 3, v -> post("settings", obj("mic_gain", v)));
        toggle(b, "Send my mic through", st.optBoolean("mic_enabled"), "mic_enabled");
        toggle(b, "Noise suppression", st.optBoolean("denoise"), "denoise");
        toggle(b, "Voice gate (silence between words)", st.optBoolean("voice_gate"), "voice_gate");
        toggle(b, "Play sounds over each other", st.optBoolean("overlap"), "overlap");
        TextView devHint = text("Pick devices and hotkeys in LiteBoard on your PC.", 13, DIM, false);
        devHint.setPadding(0, dp(10), 0, 0);
        b.addView(devHint);
        AlertDialog[] holder = new AlertDialog[1];
        Button change = button("Change PC / PIN", CARD2, v -> {
            holder[0].dismiss();
            showConnect(null);
        });
        LinearLayout.LayoutParams cl = lp(-1, dp(44), 0);
        cl.topMargin = dp(14);
        b.addView(change, cl);
        holder[0] = dialog("Settings", b);
    }
}
