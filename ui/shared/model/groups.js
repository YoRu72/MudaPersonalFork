// Long settings sections in named groups (phone): each group starts with the switch the rest depends on.
// Only the order on the page and the headings come from here; labels, texts and rules stay in the schema.
// A key that is not listed here is shown under «Other» at the end, so a new setting is never lost.
export const GROUPS = {
  'main-and-alts': [
    ['rolls', ['side_rolls_for_main', 'main_rolls_while_alt_can_claim', 'side_rolls_max_per_reset', 'side_claim_leftovers', 'main_claims_alt_rolls', 'main_claims_alt_rolls_mode', 'alts_claim_main_rolls', 'accounts_share_kakera_reacts', 'main_account_id']],
    ['setup', ['fast_setup', 'fast_setup_message', 'fast_setup_round']],
    ['giveKakera', ['auto_give_kakera', 'give_kakera_threshold', 'give_kakera_amount_mode', 'give_kakera_daily_cap', 'give_kakera_button_minimum', 'give_kakera_now_round']],
    ['giveSpheres', ['auto_give_spheres', 'spheres_keep', 'sphere_give_interval_min', 'give_spheres_now_round']],
    ['giveHarem', ['auto_give_harem', 'harem_give_trigger', 'harem_give_pages', 'harem_give_characters', 'harem_give_value', 'harem_check_hours', 'harem_give_pages_text', 'harem_keep_first_pages', 'harem_give_daily_cap']],
    ['perk10', ['auto_perk10', 'perk10_min_spheres', 'side_perk10', 'perk10_max_characters', 'perk10_daily_cap', 'perk10_amount', 'perk10_now_round']],
    ['maxPerks', ['auto_max_perks', 'max_perks_min_spheres', 'side_max_perks', 'max_perks_list', 'max_perks_keep_spheres', 'max_perks_daily_cap', 'max_perks_now_round']],
    ['shop', ['auto_shop', 'shop_save_up', 'shop_keep_spheres', 'shop_auto_pick', 'shop_perks', 'side_shop', 'shop_now_round']],
    ['oldWay', ['account_role', 'main_profile_id', 'side_order']],
  ],
  rolling: [
    ['basics', ['rolling', 'roll_speed', 'roll_interval', 'start_delay', 'delay_seconds', 'skip_initial_commands', 'hourly_tu_refresh']],
    ['dailyRolls', ['auto_rolls_enabled', 'auto_rolls_limit', 'auto_rolls_only_claim_hour', 'auto_rolls_in_key_mode']],
    ['savedRolls', ['auto_us_enabled', 'bulk_us_enabled', 'us_batch_size', 'auto_us_limit', 'auto_us_stop_on_claim']],
    ['slash', ['use_slash_rolls', 'slash_claim_limit', 'slash_claim_target', 'slash_claim_window_minutes']],
    ['keyLimit', ['pause_on_key_limit', 'key_limit_pause_scope']],
  ],
  claiming: [
    ['whatToClaim', ['min_kakera', 'max_claim_rank', 'max_like_rank', 'claim_interval', 'auto_free_claim']],
    ['bestRoll', ['claim_best_when_nothing_qualifies', 'claim_best_when', 'claim_best_min_kakera']],
    ['restore', ['auto_rt_enabled', 'auto_rt_after_claim', 'rt_min_kakera', 'rt_ignore_min_kakera_for_wishlist', 'rt_only_self_rolls', 'rt_valuable_roll_enabled', 'rt_valuable_roll_min_kakera', 'rt_in_command_channel']],
    ['lurking', ['lurker_mode', 'lurker_final_round_only', 'panic_roll_minutes']],
  ],
  'character-sniping': [
    ['othersRolls', ['snipe_mode', 'snipe_delay', 'snipe_channels', 'character_snipe_targets', 'snipe_ignore_users']],
    ['ownRolls', ['reactive_snipe_on_own_rolls', 'reactive_snipe_delay']],
    ['series', ['series_snipe_mode', 'series_wishlist', 'series_snipe_delay', 'series_snipe_only_self_rolls']],
    ['value', ['kakera_snipe_mode', 'kakera_snipe_threshold']],
    ['chat', ['enable_snipe_chat_reactions', 'snipe_chat_messages']],
  ],
  'kakera-reactions': [
    ['filters', ['kakera_filter_match_mode', 'only_chaos', 'perk_eight_only', 'shop_perk_7_only', 'mk_only', 'op_perk_5_only', 'wish_starwish_kakera_only']],
    ['clicking', ['immediate_kakera_click', 'collect_purple_kakera']],
    ['power', ['auto_dk_enabled', 'auto_dk_min_power', 'max_dk_power', 'kakera_power_thresholds']],
    ['othersKakera', ['kakera_reaction_snipe_mode', 'kakera_reaction_snipe_delay', 'kakera_reaction_snipe_targets', 'kakera_snipe_channels']],
    ['chat', ['enable_kakera_snipe_chat_reactions', 'kakera_snipe_chat_messages', 'snipe_chat_delay_min', 'snipe_chat_delay_max']],
  ],
  'wishlist-and-farming': [
    ['lists', ['wishlist', 'avoid_list', 'key_mode']],
    ['farm', ['farm_character_enabled', 'farm_character', 'farm_characters', 'farm_alts_claim_normally', 'farm_accounts', 'farm_forcedivorce_before_roll', 'farm_forcedivorce_after_claim', 'farm_forcedivorce_after_other_claim', 'forcedivorce_channel_id']],
    ['divorce', ['auto_divorce_enabled', 'auto_divorce_max_kakera', 'auto_divorce_series', 'auto_divorce_protect_wishes', 'auto_divorce_blacklist', 'auto_divorce_blacklist_series']],
  ],
  'spheres-and-emoji': [
    ['sphereAll', ['sphere_games_daily_only', 'sphere_click_targets', 'sphere_collect_any_last']],
    ['oh', ['auto_oh_enabled', 'oh_wait_enabled', 'oh_wait_count', 'oh_use_individually', 'oh_priority_order', 'oh_unknown_explore_clicks']],
    ['oc', ['auto_oc_enabled', 'oc_wait_enabled', 'oc_wait_count', 'oc_collect_after_red', 'oc_reward_priority_order']],
    ['oq', ['auto_oq_enabled', 'oq_wait_enabled', 'oq_wait_count']],
    ['ot', ['auto_ot_enabled', 'ot_wait_enabled', 'ot_wait_count']],
    ['emojis', ['claim_emojis', 'kakera_emojis', 'kakera_priority_order', 'mk_kakera_emojis', 'chaos_emojis', 'op5_kakera_emojis', 'sphere_perk_emojis']],
  ],
  advanced: [
    ['mk', ['auto_mk_enabled', 'auto_mk_full_power_only', 'mk_bypass_power_check']],
    ['dk', ['dk_power_management', 'dk_schedule_time']],
    ['panic', ['snipe_ignore_min_kakera_reset', 'claim_rounds_thresholds', 'enable_hybrid_panic_claim', 'hybrid_panic_instant_claim_max_rank', 'hybrid_panic_instant_claim_min_kakera']],
    ['resets', ['auto_reset_minute', 'server_reset_minute']],
    ['logs', ['save_logs_txt', 'logs_keep_days', 'logs_max_mb', 'debug_mode', 'debug_log_categories']],
    ['other', ['auto_p_enabled', 'randomized_claim_reactions', 'reactive_kakera_delay_range', 'kl_arlp_every', 'autostart']],
  ],
};

/** The section's keys as [{id, keys}]; one group without an id when the section has no groups. */
export function groupsOf(section) {
  const plan = GROUPS[section.id];
  if (!plan) return [{ id: '', keys: section.keys }];
  const left = new Set(section.keys);
  const out = plan.map(([id, keys]) => ({ id, keys: keys.filter((k) => left.delete(k)) })).filter((g) => g.keys.length);
  if (left.size) {
    const other = out.find((g) => g.id === 'other');
    if (other) other.keys.push(...left); else out.push({ id: 'other', keys: [...left] });
  }
  return out;
}
