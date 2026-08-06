/*
 * heroes.js — Marvel Rivals hero + ability cooldown data.
 *
 * HOW TO EDIT (important!):
 *   - Cooldown values ("cd") are in SECONDS. They change with balance patches,
 *     and a few below are marked APPROX because public sources were vague.
 *     You can correct any value live in the app (Settings gear on each ability)
 *     without touching this file — your edits are saved on the phone.
 *   - "key" is just a display label for the button you press; the app never
 *     reads your keyboard, it only watches the icon on screen. Edit freely.
 *   - "mode":
 *        "timer"  -> app starts a countdown when it sees the icon light up/dim,
 *                    then calls out when the countdown finishes.
 *        "ready"  -> charge/resource abilities (Ultimates, energy bars). There is
 *                    no fixed timer, so the app ONLY calls out when it visually
 *                    sees the icon become ready/bright again.
 *   - "callout" is the spoken phrase. Keep it short so it lands fast.
 *
 * Data sources (Season 7, 2026): marvelrivals.fandom.com, marvelrivals.wiki.gg,
 * mobalytics.gg, esports.gg. Verify against your in-game numbers and adjust.
 */

const HEROES = {
  iron_man: {
    name: "Iron Man",
    role: "Duelist",
    color: "#e0a83a",
    note: "Armor Overdrive / Micro-Missile cooldowns are APPROX — confirm in-game and edit.",
    abilities: [
      { id: "armor_overdrive",  name: "Armor Overdrive",       key: "E",     mode: "timer", cd: 12, approx: true,  callout: "Overdrive ready" },
      { id: "micro_missiles",   name: "Micro-Missile Barrage", key: "F",     mode: "timer", cd: 8,  approx: true,  callout: "Missiles ready" },
      { id: "hyper_velocity",   name: "Hyper-Velocity",        key: "Shift", mode: "ready", cd: null,               callout: "Boost ready" },
      { id: "ultimate",         name: "Invincible Pulse Cannon", key: "Q",   mode: "ready", cd: null,               callout: "Ultimate ready" }
    ]
  },

  squirrel_girl: {
    name: "Squirrel Girl",
    role: "Duelist",
    color: "#b5651d",
    note: "Blockade / Tail Bounce / Mammal Bond cooldowns are APPROX — confirm and edit.",
    abilities: [
      { id: "blockade",     name: "Squirrel Blockade", key: "RMB",   mode: "timer", cd: 15, approx: true, callout: "Blockade ready" },
      { id: "tail_bounce",  name: "Tail Bounce",       key: "Shift", mode: "timer", cd: 13, approx: true, callout: "Bounce ready" },
      { id: "mammal_bond",  name: "Mammal Bond",       key: "E",     mode: "timer", cd: 12, approx: true, callout: "Mammal Bond ready" },
      { id: "squirrel_horde", name: "Squirrel Horde",  key: "F",     mode: "timer", cd: 15,               callout: "Squirrels ready" },
      { id: "ultimate",     name: "Unbeatable Squirrel Tsunami", key: "Q", mode: "ready", cd: null,       callout: "Ultimate ready" }
    ]
  },

  namor: {
    name: "Namor",
    role: "Duelist",
    color: "#2f8fd6",
    note: "Aquatic Dominion has 2 charges at 10s each; Wrath cooldown is APPROX.",
    abilities: [
      { id: "monstro",   name: "Aquatic Dominion (Monstro)", key: "E",     mode: "timer", cd: 10, charges: 2, callout: "Monstro ready" },
      { id: "blessing",  name: "Blessing of the Deep",       key: "Shift", mode: "timer", cd: 20,             callout: "Bubble ready" },
      { id: "wrath",     name: "Wrath of the Seven Seas",    key: "RMB",   mode: "timer", cd: 6, approx: true, callout: "Wrath ready" },
      { id: "ultimate",  name: "Horn of Proteus",            key: "Q",     mode: "ready", cd: null,           callout: "Ultimate ready" }
    ]
  },

  punisher: {
    name: "The Punisher",
    role: "Duelist",
    color: "#6b7280",
    note: "Ability keybinds vary by build — relabel to match your setup.",
    abilities: [
      { id: "scourge",  name: "Scourge Grenade",     key: "E",     mode: "timer", cd: 8,               callout: "Grenade ready" },
      { id: "turret",   name: "Culling Turret",      key: "Shift", mode: "timer", cd: 20,              callout: "Turret ready" },
      { id: "grapple",  name: "Vantage Connection",  key: "F",     mode: "timer", cd: 20,              callout: "Grapple ready" },
      { id: "ultimate", name: "Final Judgement",     key: "Q",     mode: "ready", cd: null,            callout: "Ultimate ready" }
    ]
  },

  loki: {
    name: "Loki",
    role: "Strategist",
    color: "#3aa76d",
    note: "Regeneration Domain is 30s (some patches 25s). Doppelganger cd is APPROX.",
    abilities: [
      { id: "regen_domain", name: "Regeneration Domain", key: "E",     mode: "timer", cd: 30,              callout: "Domain ready" },
      { id: "deception",    name: "Deception",           key: "Shift", mode: "timer", cd: 15,              callout: "Deception ready" },
      { id: "doppelganger", name: "Doppelganger",        key: "F",     mode: "timer", cd: 5, approx: true, callout: "Clone ready" },
      { id: "ultimate",     name: "God of Mischief",     key: "Q",     mode: "ready", cd: null,            callout: "Ultimate ready" }
    ]
  },

  jubilee: {
    name: "Jubilee",
    role: "Strategist",
    color: "#ff5fa2",
    note: "Sparking Sprint is a 16s recharge bar (not a true cooldown).",
    abilities: [
      { id: "dazzling_detonation", name: "Dazzling Detonation", key: "E",     mode: "timer", cd: 12,       callout: "Detonation ready" },
      { id: "sparking_sprint",     name: "Sparking Sprint",     key: "Shift", mode: "ready", cd: null,     callout: "Sprint ready" },
      { id: "ultimate",            name: "Firework Finale",     key: "Q",     mode: "ready", cd: null,     callout: "Ultimate ready" }
    ]
  }
};

// Order heroes appear in the picker.
const HERO_ORDER = ["iron_man", "squirrel_girl", "namor", "punisher", "loki", "jubilee"];
