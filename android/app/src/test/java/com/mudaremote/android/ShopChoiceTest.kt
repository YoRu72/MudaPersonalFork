package com.mudaremote.android

import org.json.JSONArray
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ShopChoiceTest {
    @Test
    fun theBotChoosesUnlessTheListLeavesPerksOut() {
        assertTrue(ShopChoice.botChooses(null))
        assertTrue(ShopChoice.botChooses(JSONArray()))
        assertTrue(ShopChoice.botChooses(JSONArray("[3,1,2,4,5,6,7,8,9,10]")))
        assertFalse(ShopChoice.botChooses(JSONArray("[5,3]")))
        assertFalse(ShopChoice.botChooses("5, 3"))
    }
}
