package com.sparesparrow.nfcbridge;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class TagInfoTest {
    @Test public void namesTags() {
        assertEquals("MIFARE Classic 1K", TagInfo.nameFromSak(0x08));
        assertEquals("MIFARE Classic 1K", TagInfo.nameFromSak((byte) 0x88));
        assertEquals("MIFARE Classic 4K", TagInfo.nameFromSak(0x18));
        assertEquals("NFC-A", TagInfo.nameFromSak(0x77));
        for (int sak = 0; sak < 256; sak++) assertTrue(TagInfo.nameFromSak(sak).length() <= 40);
    }

    @Test public void sendsOnlyTheEndOfTheId() {
        assertEquals("CCDD", TagInfo.shortId(new byte[] {4, (byte) 0xaa, (byte) 0xbb, (byte) 0xcc, (byte) 0xdd}));
        assertEquals("", TagInfo.shortId(null));
    }

    /** The same text is the good message in pico-wifi/tests/nfc_feed_test.gd. */
    @Test public void messageFitsTheHeadset() {
        assertEquals("{\"v\":1,\"op\":\"read\",\"tag\":\"MIFARE Classic 1K\",\"id\":\"3F2A\",\"bytes\":752}",
            TagInfo.message("read", "MIFARE Classic 1K", "3F2A", 752));
    }

    @Test public void takesOnlyNumericAddresses() {
        assertArrayEquals(new byte[] {(byte) 192, (byte) 168, 0, 12}, TagInfo.address(" 192.168.0.12 "));
        assertNull(TagInfo.address("example.com"));
        assertNull(TagInfo.address("1.2.3"));
        assertNull(TagInfo.address("1.2.3.256"));
        assertNull(TagInfo.address(""));
    }
}
