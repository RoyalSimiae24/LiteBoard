package com.royalsimiae.liteboard;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/** Talks to the LiteBoard app on the PC over your Wi-Fi. */
public class Api {

    public static final int DISCOVERY_PORT = 8766;

    public static class ApiException extends Exception {
        public final boolean badPin;

        public ApiException(String msg, boolean badPin) {
            super(msg);
            this.badPin = badPin;
        }
    }

    public static class FoundPc {
        public final String host;
        public final int port;
        public final String name;

        FoundPc(String host, int port, String name) {
            this.host = host;
            this.port = port;
            this.name = name;
        }
    }

    public final String host;
    public final int port;
    public final String pin;

    public Api(String host, int port, String pin) {
        this.host = host;
        this.port = port;
        this.pin = pin;
    }

    private HttpURLConnection open(String path, String method, int readTimeout) throws IOException {
        URL url = new URL("http://" + host + ":" + port + "/api/" + path);
        HttpURLConnection c = (HttpURLConnection) url.openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(3000);
        c.setReadTimeout(readTimeout);
        c.setUseCaches(false);
        c.setRequestProperty("X-LB", "1");
        c.setRequestProperty("X-Key", pin);
        return c;
    }

    private static String readAll(InputStream in) throws IOException {
        if (in == null) return "";
        ByteArrayOutputStream b = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) b.write(buf, 0, n);
        in.close();
        return new String(b.toByteArray(), StandardCharsets.UTF_8);
    }

    private JSONObject finish(HttpURLConnection c) throws IOException, ApiException {
        try {
            int code = c.getResponseCode();
            String body = readAll(code < 400 ? c.getInputStream() : c.getErrorStream());
            JSONObject j;
            try {
                j = body.isEmpty() ? new JSONObject() : new JSONObject(body);
            } catch (JSONException e) {
                j = new JSONObject();
            }
            if (code == 401) throw new ApiException("Wrong PIN", true);
            if (code >= 400) throw new ApiException(j.optString("error", "Error " + code), false);
            return j;
        } finally {
            c.disconnect();
        }
    }

    public JSONObject get(String path) throws IOException, ApiException {
        return finish(open(path, "GET", 5000));
    }

    public JSONObject post(String path, JSONObject body) throws IOException, ApiException {
        HttpURLConnection c = open(path, "POST", 10000);
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/json");
        byte[] data = body.toString().getBytes(StandardCharsets.UTF_8);
        c.setFixedLengthStreamingMode(data.length);
        OutputStream o = c.getOutputStream();
        o.write(data);
        o.close();
        return finish(c);
    }

    /** Uploads a sound file. size must be the exact byte count. */
    public JSONObject upload(String name, InputStream in, long size) throws IOException, ApiException {
        HttpURLConnection c = open("upload", "POST", 120000);
        c.setDoOutput(true);
        c.setRequestProperty("Content-Type", "application/octet-stream");
        c.setRequestProperty("X-Filename", URLEncoder.encode(name, "UTF-8").replace("+", "%20"));
        c.setFixedLengthStreamingMode(size);
        OutputStream o = c.getOutputStream();
        byte[] buf = new byte[65536];
        int n;
        while ((n = in.read(buf)) > 0) o.write(buf, 0, n);
        in.close();
        o.close();
        return finish(c);
    }

    /** Shouts "is LiteBoard here?" on the Wi-Fi and collects the PCs that answer. */
    public static List<FoundPc> discover(int waitMs) {
        List<FoundPc> found = new ArrayList<>();
        DatagramSocket s = null;
        try {
            s = new DatagramSocket();
            s.setBroadcast(true);
            s.setSoTimeout(300);
            byte[] msg = "LITEBOARD_DISCOVER".getBytes(StandardCharsets.UTF_8);
            s.send(new DatagramPacket(msg, msg.length, InetAddress.getByName("255.255.255.255"), DISCOVERY_PORT));
            long end = System.currentTimeMillis() + waitMs;
            byte[] buf = new byte[1024];
            while (System.currentTimeMillis() < end) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                try {
                    s.receive(p);
                } catch (SocketTimeoutException e) {
                    continue;
                }
                try {
                    JSONObject j = new JSONObject(new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8));
                    if (!"LiteBoard".equals(j.optString("app"))) continue;
                    String host = p.getAddress().getHostAddress();
                    boolean dup = false;
                    for (FoundPc f : found) if (f.host.equals(host)) dup = true;
                    if (!dup) found.add(new FoundPc(host, j.optInt("port", 8765), j.optString("name", host)));
                } catch (JSONException ignored) {
                }
            }
        } catch (IOException ignored) {
        } finally {
            if (s != null) s.close();
        }
        return found;
    }
}
