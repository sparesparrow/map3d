package com.sparesparrow.nfcbridge;

import android.app.Activity;
import android.nfc.NdefMessage;
import android.nfc.NdefRecord;
import android.nfc.NfcAdapter;
import android.nfc.Tag;
import android.nfc.TagLostException;
import android.nfc.tech.MifareClassic;
import android.nfc.tech.MifareUltralight;
import android.nfc.tech.Ndef;
import android.nfc.tech.NdefFormatable;
import android.nfc.tech.NfcA;
import android.nfc.tech.NfcB;
import android.nfc.tech.NfcF;
import android.nfc.tech.NfcV;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.IOException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;

/** Reads the tag held to the phone, or writes text to it when asked, and tells the headset what happened. */
public class MainActivity extends Activity implements NfcAdapter.ReaderCallback {
    private static final int PORT = 47800;    // NfcFeed.PORT in pico-wifi
    private static final int TECH = NfcAdapter.FLAG_READER_NFC_A | NfcAdapter.FLAG_READER_NFC_B
        | NfcAdapter.FLAG_READER_NFC_F | NfcAdapter.FLAG_READER_NFC_V;

    private NfcAdapter nfc;
    private EditText address;
    private EditText text;
    private Button write;
    private TextView log;
    private volatile String target = "";
    private volatile String toWrite;    // null = only read

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        nfc = NfcAdapter.getDefaultAdapter(this);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(48, 48, 48, 48);
        page.setFitsSystemWindows(true);
        address = new EditText(this);
        address.setHint("Adresa brýlí (řádek NFC v brýlích)");
        address.setInputType(InputType.TYPE_CLASS_PHONE);
        address.setText(getPreferences(MODE_PRIVATE).getString("address", ""));
        target = address.getText().toString();
        address.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) {}
            @Override public void onTextChanged(CharSequence s, int a, int b, int c) {}
            @Override public void afterTextChanged(Editable s) { target = s.toString(); }
        });
        text = new EditText(this);
        text.setHint("Text k zápisu na štítek");
        write = new Button(this);
        write.setText("Zapsat na další štítek (přepíše obsah)");
        write.setOnClickListener(v -> {
            toWrite = toWrite == null && text.length() > 0 ? text.getText().toString() : null;
            show(toWrite == null ? "Zápis zrušen, jen čtu." : "Přilož štítek, zapíšu text.");
        });
        log = new TextView(this);
        log.setTextSize(18);
        page.addView(address);
        page.addView(text);
        page.addView(write);
        page.addView(log);
        setContentView(page);
    }

    @Override protected void onResume() {
        super.onResume();
        if (nfc == null || !nfc.isEnabled()) {
            show("NFC je vypnuté nebo ho telefon nemá.");
            return;
        }
        nfc.enableReaderMode(this, this, TECH, null);
        show("Přilož štítek k zadní straně telefonu.");
    }

    @Override protected void onPause() {
        super.onPause();
        toWrite = null;
        getPreferences(MODE_PRIVATE).edit().putString("address", address.getText().toString()).apply();
        if (nfc != null) nfc.disableReaderMode(this);
    }

    /** Runs on its own thread, so the network is allowed here. */
    @Override public void onTagDiscovered(Tag tag) {
        String name = name(tag);
        String id = TagInfo.shortId(tag.getId());
        String text = toWrite;
        toWrite = null;
        String op = text == null ? "read" : "write";
        int bytes = 0;
        String problem = "";
        try {
            bytes = text == null ? read(tag) : write(tag, text);
        } catch (Exception e) {    // the tag moved away, is locked, or does not take text
            op = "error";
            problem = e.getMessage() == null ? "štítek se ztratil" : e.getMessage();
        }
        String sent = send(TagInfo.message(op, name, id, bytes));
        String what = op.equals("read") ? "Přečteno " + bytes + " B" : op.equals("write") ? "Zapsáno " + bytes + " B" : "Chyba: " + problem;
        show(name + (id.isEmpty() ? "" : " …" + id) + "\n" + what + "\n" + sent);
    }

    private static String name(Tag tag) {
        NfcA a = NfcA.get(tag);
        if (a != null) return TagInfo.nameFromSak(a.getSak());
        if (NfcB.get(tag) != null) return "NFC-B";
        if (NfcF.get(tag) != null) return "FeliCa";
        if (NfcV.get(tag) != null) return "NFC-V (ISO 15693)";
        return "NFC";
    }

    /** How many bytes can be read openly. The content itself is not kept. */
    private static int read(Tag tag) throws IOException {
        Ndef ndef = Ndef.get(tag);
        if (ndef != null) {
            NdefMessage message = ndef.getCachedNdefMessage();
            return message == null ? 0 : message.getByteArrayLength();
        }
        MifareClassic classic = MifareClassic.get(tag);
        if (classic != null) {
            try (MifareClassic c = classic) {
                c.connect();
                int bytes = 0;
                for (int s = 0; s < c.getSectorCount(); s++) {
                    if (!c.authenticateSectorWithKeyA(s, MifareClassic.KEY_DEFAULT)) continue;
                    try {
                        for (int b = 0; b < c.getBlockCountInSector(s); b++) bytes += c.readBlock(c.sectorToBlock(s) + b).length;
                    } catch (TagLostException e) {
                        throw e;
                    } catch (IOException e) {
                        // a block that may not be read; the other sectors still count
                    }
                }
                return bytes;
            }
        }
        MifareUltralight ultralight = MifareUltralight.get(tag);
        if (ultralight != null) {
            try (MifareUltralight u = ultralight) {
                u.connect();
                return u.readPages(4).length;
            }
        }
        return 0;
    }

    private static int write(Tag tag, String text) throws Exception {
        NdefMessage message = new NdefMessage(NdefRecord.createTextRecord("cs", text));
        Ndef ndef = Ndef.get(tag);
        if (ndef != null) {
            try (Ndef n = ndef) {
                n.connect();
                if (!n.isWritable()) throw new IOException("štítek je zamčený");
                if (n.getMaxSize() < message.getByteArrayLength()) throw new IOException("text se nevejde");
                n.writeNdefMessage(message);
            }
            return message.getByteArrayLength();
        }
        NdefFormatable blank = NdefFormatable.get(tag);
        if (blank == null) throw new IOException("na tenhle štítek text zapsat neumím");
        try (NdefFormatable f = blank) {
            f.connect();
            f.format(message);
        }
        return message.getByteArrayLength();
    }

    private String send(String message) {
        byte[] to = TagInfo.address(target);
        if (to == null) return "Neodesláno: vyplň adresu brýlí.";
        byte[] data = message.getBytes(StandardCharsets.US_ASCII);
        try (DatagramSocket socket = new DatagramSocket()) {
            socket.send(new DatagramPacket(data, data.length, InetAddress.getByAddress(to), PORT));
            return "Odesláno do brýlí.";
        } catch (IOException e) {
            return "Neodesláno: " + e.getMessage();
        }
    }

    private void show(String message) {
        runOnUiThread(() -> log.setText(message));
    }
}
