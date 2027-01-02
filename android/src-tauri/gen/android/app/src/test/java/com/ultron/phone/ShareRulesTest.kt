package com.ultron.phone

import java.net.InetAddress
import java.net.URL
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareRulesTest {
    @Test fun findsTheLink() {
        assertEquals("https://example.com/a?b=1", ShareRules.link("Look at this: https://example.com/a?b=1."))
        assertEquals("https://example.com/a", ShareRules.link("http://example.com/a"))
        assertNull(ShareRules.link("No link here, only www and words"))
    }

    @Test fun onlyWebPages() {
        assertTrue(ShareRules.isWeb(URL("https://example.com/a")))
        for (bad in listOf("http://example.com:8080/a", "https://example.com:8443/a", "https://me:secret@example.com/")) {
            assertFalse(bad, ShareRules.isWeb(ShareRules.https(URL(bad))))
        }
    }

    @Test fun nothingInYourHome() {
        for (home in listOf("127.0.0.1", "192.168.1.1", "10.0.0.5", "172.16.3.4", "169.254.169.254", "100.101.102.103", "0.0.0.0", "::1", "fd7a:115c:a1e0::1", "fe80::1"))
            assertFalse(home, ShareRules.isPublic(InetAddress.getByName(home)))
        for (web in listOf("93.184.216.34", "100.128.0.1", "2606:2800:220:1:248:1893:25c8:1946"))
            assertTrue(web, ShareRules.isPublic(InetAddress.getByName(web)))
    }

    @Test fun onlyFilesTheOtherAppHandsOver() {
        val me = "com.ultron.phone"
        assertTrue(ShareRules.mayOpen("content", "com.google.android.apps.photos.contentprovider", me))
        assertFalse(ShareRules.mayOpen("file", "", me))
        assertFalse(ShareRules.mayOpen("content", "$me.fileprovider", me))
        assertFalse(ShareRules.mayOpen("content", "0@$me.fileprovider", me))
        assertFalse(ShareRules.mayOpen("content", null, me))
    }
}
