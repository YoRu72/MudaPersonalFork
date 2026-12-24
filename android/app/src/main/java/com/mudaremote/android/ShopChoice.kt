package com.mudaremote.android

import org.json.JSONArray

/**
 * «Let the bot choose the perks» for a profile stored before that setting existed: the rule of
 * `bot_chooses` in mudae_core/shop_upgrade.py, for the classic screen, which stores the default of every missing key.
 */
object ShopChoice {
    /** On, unless the list is a true selection (some perks of the shop, not all ten). */
    fun botChooses(perks: Any?): Boolean {
        val items = when (perks) {
            is JSONArray -> (0 until perks.length()).map { perks.opt(it) }
            is String -> perks.split(',', ';', ' ')
            else -> emptyList()
        }
        val chosen = items.mapNotNull { it?.toString()?.trim()?.toIntOrNull() }.filter { it in 1..10 }.toSet()
        return chosen.isEmpty() || chosen.size == 10
    }
}
