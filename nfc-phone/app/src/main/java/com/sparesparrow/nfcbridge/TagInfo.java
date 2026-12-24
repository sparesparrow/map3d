package com.sparesparrow.nfcbridge;

import java.util.Locale;

/** The part without Android classes: names of tags and the message for the headset. */
final class TagInfo {
    private TagInfo() {}

    /** Best guess from the tag's SAK byte (NXP AN10833); works on phones that cannot read MIFARE Classic. */
    static String nameFromSak(int sak) {
        switch (sak & 0xff) {
            case 0x00: return "NTAG / Ultralight";
            case 0x09: return "MIFARE Classic Mini";
            case 0x08:
            case 0x88: return "MIFARE Classic 1K";
            case 0x18: return "MIFARE Classic 4K";
            case 0x20: return "ISO-DEP (DESFire...)";
            default: return "NFC-A";
        }
    }

    /** Only the last two bytes: enough to tell two tags apart, not enough to copy one. */
    static String shortId(byte[] id) {
        if (id == null || id.length < 2) return "";
        return String.format(Locale.ROOT, "%02X%02X", id[id.length - 2] & 0xff, id[id.length - 1] & 0xff);
    }

    /** See pico-wifi/scripts/nfc_feed.gd. Every value comes from this class, so nothing needs escaping. */
    static String message(String op, String tag, String shortId, int bytes) {
        return "{\"v\":1,\"op\":\"" + op + "\",\"tag\":\"" + tag + "\",\"id\":\"" + shortId + "\",\"bytes\":" + bytes + "}";
    }

    /** The four numbers of an IPv4 address, or null. Never a name, so nothing is looked up on the internet. */
    static byte[] address(String text) {
        String[] parts = text.trim().split("\\.", -1);
        if (parts.length != 4) return null;
        byte[] out = new byte[4];
        for (int i = 0; i < 4; i++) {
            if (!parts[i].matches("[0-9]{1,3}") || Integer.parseInt(parts[i]) > 255) return null;
            out[i] = (byte) Integer.parseInt(parts[i]);
        }
        return out;
    }
}
