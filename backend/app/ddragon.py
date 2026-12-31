"""Riot Data Dragon metadata loader with caching and offline fallback."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# Curated fallback set (40 iconic champions across all 5 roles) using real Riot IDs.
FALLBACK_VERSION = "14.24.1"

# Consumables, elixirs, wards, and trinkets excluded from starting item rankings.
EXCLUDED_STARTER_IDS: frozenset[int] = frozenset({
    2003,  # Health Potion
    2010,  # Total Biscuit of Everlasting Will
    2031,  # Refillable Potion
    2033,  # Corrupting Potion
    2055,  # Control Ward
    2138,  # Elixir of Iron
    2139,  # Elixir of Sorcery
    2140,  # Elixir of Wrath
    3340,  # Stealth Ward
    3363,  # Farsight Alteration
    3364,  # Oracle Lens
})

FALLBACK_CHAMPIONS: dict[int, dict[str, Any]] = {
    266: {"id": 266, "key": "Aatrox", "name": "Aatrox", "title": "the Darkin Blade"},
    103: {"id": 103, "key": "Ahri", "name": "Ahri", "title": "the Nine-Tailed Fox"},
    12: {"id": 12, "key": "Alistar", "name": "Alistar", "title": "the Minotaur"},
    32: {"id": 32, "key": "Amumu", "name": "Amumu", "title": "the Sad Mummy"},
    22: {"id": 22, "key": "Ashe", "name": "Ashe", "title": "the Frost Archer"},
    51: {"id": 51, "key": "Caitlyn", "name": "Caitlyn", "title": "the Sheriff of Piltover"},
    164: {"id": 164, "key": "Camille", "name": "Camille", "title": "the Steel Shadow"},
    122: {"id": 122, "key": "Darius", "name": "Darius", "title": "the Hand of Noxus"},
    131: {"id": 131, "key": "Diana", "name": "Diana", "title": "Scorn of the Moon"},
    36: {"id": 36, "key": "DrMundo", "name": "Dr. Mundo", "title": "the Madman of Zaun"},
    81: {"id": 81, "key": "Ezreal", "name": "Ezreal", "title": "the Prodigal Explorer"},
    114: {"id": 114, "key": "Fiora", "name": "Fiora", "title": "the Grand Duelist"},
    3: {"id": 3, "key": "Galio", "name": "Galio", "title": "the Colossus"},
    79: {"id": 79, "key": "Gragas", "name": "Gragas", "title": "the Rabble Rouser"},
    104: {"id": 104, "key": "Graves", "name": "Graves", "title": "the Outlaw"},
    120: {"id": 120, "key": "Hecarim", "name": "Hecarim", "title": "the Shadow of War"},
    59: {"id": 59, "key": "JarvanIV", "name": "Jarvan IV", "title": "the Exemplar of Demacia"},
    24: {"id": 24, "key": "Jax", "name": "Jax", "title": "Grandmaster at Arms"},
    202: {"id": 202, "key": "Jhin", "name": "Jhin", "title": "the Virtuoso"},
    222: {"id": 222, "key": "Jinx", "name": "Jinx", "title": "the Loose Cannon"},
    145: {"id": 145, "key": "Kaisa", "name": "Kai'Sa", "title": "Daughter of the Void"},
    10: {"id": 10, "key": "Kayle", "name": "Kayle", "title": "the Righteous"},
    121: {"id": 121, "key": "Khazix", "name": "Kha'Zix", "title": "the Voidreaver"},
    64: {"id": 64, "key": "LeeSin", "name": "Lee Sin", "title": "the Blind Monk"},
    89: {"id": 89, "key": "Leona", "name": "Leona", "title": "the Radiant Dawn"},
    117: {"id": 117, "key": "Lulu", "name": "Lulu", "title": "the Fae Sorceress"},
    99: {"id": 99, "key": "Lux", "name": "Lux", "title": "the Lady of Luminosity"},
    54: {"id": 54, "key": "Malphite", "name": "Malphite", "title": "Shard of the Monolith"},
    111: {"id": 111, "key": "Nautilus", "name": "Nautilus", "title": "the Titan of the Depth"},
    56: {"id": 56, "key": "Nocturne", "name": "Nocturne", "title": "the Eternal Nightmare"},
    2: {"id": 2, "key": "Olaf", "name": "Olaf", "title": "the Berserker"},
    61: {"id": 61, "key": "Orianna", "name": "Orianna", "title": "the Lady of Clockwork"},
    516: {"id": 516, "key": "Ornn", "name": "Ornn", "title": "The Fire below the Mountain"},
    58: {"id": 58, "key": "Renekton", "name": "Renekton", "title": "the Butcher of the Sands"},
    526: {"id": 526, "key": "Rell", "name": "Rell", "title": "the Iron Maiden"},
    16: {"id": 16, "key": "Soraka", "name": "Soraka", "title": "the Starchild"},
    134: {"id": 134, "key": "Syndra", "name": "Syndra", "title": "the Dark Sovereign"},
    412: {"id": 412, "key": "Thresh", "name": "Thresh", "title": "the Chain Warden"},
    254: {"id": 254, "key": "Vi", "name": "Vi", "title": "the Piltover Enforcer"},
    112: {"id": 112, "key": "Viktor", "name": "Viktor", "title": "the Machine Herald"},
    157: {"id": 157, "key": "Yasuo", "name": "Yasuo", "title": "the Unforgiven"},
    238: {"id": 238, "key": "Zed", "name": "Zed", "title": "the Master of Shadows"},
}

FALLBACK_ITEMS: dict[int, dict[str, Any]] = {
    # Starting (slot 0)
    1055: {"id": 1055, "name": "Doran's Blade", "gold": 450, "slot_type": "starting"},
    1056: {"id": 1056, "name": "Doran's Ring", "gold": 400, "slot_type": "starting"},
    1054: {"id": 1054, "name": "Doran's Shield", "gold": 450, "slot_type": "starting"},
    1101: {"id": 1101, "name": "Scorchclaw Pup", "gold": 450, "slot_type": "starting"},
    1102: {"id": 1102, "name": "Gustwalker Hatchling", "gold": 450, "slot_type": "starting"},
    1103: {"id": 1103, "name": "Mosstomper Seedling", "gold": 450, "slot_type": "starting"},
    3865: {"id": 3865, "name": "World Atlas", "gold": 400, "slot_type": "starting"},
    # Boots (slot 1)
    3006: {"id": 3006, "name": "Berserker's Greaves", "gold": 1100, "slot_type": "boots"},
    3020: {"id": 3020, "name": "Sorcerer's Shoes", "gold": 1100, "slot_type": "boots"},
    3047: {"id": 3047, "name": "Plated Steelcaps", "gold": 1200, "slot_type": "boots"},
    3111: {"id": 3111, "name": "Mercury's Treads", "gold": 1300, "slot_type": "boots"},
    3158: {"id": 3158, "name": "Ionian Boots of Lucidity", "gold": 900, "slot_type": "boots"},
    3009: {"id": 3009, "name": "Boots of Swiftness", "gold": 1000, "slot_type": "boots"},
    # Completed Legendary Items (slots 2..6)
    6692: {"id": 6692, "name": "Eclipse", "gold": 2900, "slot_type": "completed"},
    6610: {"id": 6610, "name": "Sundered Sky", "gold": 3100, "slot_type": "completed"},
    3078: {"id": 3078, "name": "Trinity Force", "gold": 3333, "slot_type": "completed"},
    3071: {"id": 3071, "name": "Black Cleaver", "gold": 3000, "slot_type": "completed"},
    3053: {"id": 3053, "name": "Sterak's Gage", "gold": 3200, "slot_type": "completed"},
    6333: {"id": 6333, "name": "Death's Dance", "gold": 3300, "slot_type": "completed"},
    3153: {"id": 3153, "name": "Blade of The Ruined King", "gold": 3200, "slot_type": "completed"},
    3074: {"id": 3074, "name": "Ravenous Hydra", "gold": 3300, "slot_type": "completed"},
    3748: {"id": 3748, "name": "Titanic Hydra", "gold": 3300, "slot_type": "completed"},
    3161: {"id": 3161, "name": "Spear of Shojin", "gold": 3100, "slot_type": "completed"},
    6676: {"id": 6676, "name": "The Collector", "gold": 3000, "slot_type": "completed"},
    3031: {"id": 3031, "name": "Infinity Edge", "gold": 3600, "slot_type": "completed"},
    3036: {"id": 3036, "name": "Lord Dominik's Regards", "gold": 3000, "slot_type": "completed"},
    3033: {"id": 3033, "name": "Mortal Reminder", "gold": 3200, "slot_type": "completed"},
    3046: {"id": 3046, "name": "Phantom Dancer", "gold": 2650, "slot_type": "completed"},
    3094: {"id": 3094, "name": "Rapid Firecannon", "gold": 2650, "slot_type": "completed"},
    6672: {"id": 6672, "name": "Kraken Slayer", "gold": 3100, "slot_type": "completed"},
    3072: {"id": 3072, "name": "Bloodthirster", "gold": 3400, "slot_type": "completed"},
    3004: {"id": 3004, "name": "Manamune", "gold": 2900, "slot_type": "completed"},
    6697: {"id": 6697, "name": "Hubris", "gold": 3000, "slot_type": "completed"},
    6696: {"id": 6696, "name": "Axiom Arc", "gold": 3000, "slot_type": "completed"},
    3814: {"id": 3814, "name": "Edge of Night", "gold": 3000, "slot_type": "completed"},
    6655: {"id": 6655, "name": "Luden's Companion", "gold": 2850, "slot_type": "completed"},
    6653: {"id": 6653, "name": "Liandry's Torment", "gold": 3000, "slot_type": "completed"},
    3118: {"id": 3118, "name": "Malignance", "gold": 2700, "slot_type": "completed"},
    4645: {"id": 4645, "name": "Shadowflame", "gold": 3200, "slot_type": "completed"},
    3089: {"id": 3089, "name": "Rabadon's Deathcap", "gold": 3600, "slot_type": "completed"},
    3157: {"id": 3157, "name": "Zhonya's Hourglass", "gold": 3250, "slot_type": "completed"},
    3135: {"id": 3135, "name": "Void Staff", "gold": 3000, "slot_type": "completed"},
    3165: {"id": 3165, "name": "Morellonomicon", "gold": 2950, "slot_type": "completed"},
    3102: {"id": 3102, "name": "Banshee's Veil", "gold": 3000, "slot_type": "completed"},
    3115: {"id": 3115, "name": "Nashor's Tooth", "gold": 3000, "slot_type": "completed"},
    3068: {"id": 3068, "name": "Sunfire Aegis", "gold": 2700, "slot_type": "completed"},
    3084: {"id": 3084, "name": "Heartsteel", "gold": 3000, "slot_type": "completed"},
    3075: {"id": 3075, "name": "Thornmail", "gold": 2450, "slot_type": "completed"},
    3143: {"id": 3143, "name": "Randuin's Omen", "gold": 2700, "slot_type": "completed"},
    3065: {"id": 3065, "name": "Spirit Visage", "gold": 2700, "slot_type": "completed"},
    2504: {"id": 2504, "name": "Kaenic Rookern", "gold": 2900, "slot_type": "completed"},
    3110: {"id": 3110, "name": "Frozen Heart", "gold": 2500, "slot_type": "completed"},
    3190: {"id": 3190, "name": "Locket of the Iron Solari", "gold": 2200, "slot_type": "completed"},
    3050: {"id": 3050, "name": "Zeke's Convergence", "gold": 2200, "slot_type": "completed"},
    3107: {"id": 3107, "name": "Redemption", "gold": 2300, "slot_type": "completed"},
    3504: {"id": 3504, "name": "Ardent Censer", "gold": 2200, "slot_type": "completed"},
    2065: {"id": 2065, "name": "Shurelya's Battlesong", "gold": 2200, "slot_type": "completed"},
    6617: {"id": 6617, "name": "Moonstone Renewer", "gold": 2200, "slot_type": "completed"},
    6620: {"id": 6620, "name": "Echoes of Helia", "gold": 2200, "slot_type": "completed"},
}

FALLBACK_KEYSTONES: dict[int, dict[str, Any]] = {
    8010: {"id": 8010, "name": "Conqueror", "tree_id": 8000, "tree_name": "Precision"},
    8005: {"id": 8005, "name": "Press the Attack", "tree_id": 8000, "tree_name": "Precision"},
    8008: {"id": 8008, "name": "Lethal Tempo", "tree_id": 8000, "tree_name": "Precision"},
    8021: {"id": 8021, "name": "Fleet Footwork", "tree_id": 8000, "tree_name": "Precision"},
    8112: {"id": 8112, "name": "Electrocute", "tree_id": 8100, "tree_name": "Domination"},
    8128: {"id": 8128, "name": "Dark Harvest", "tree_id": 8100, "tree_name": "Domination"},
    9923: {"id": 9923, "name": "Hail of Blades", "tree_id": 8100, "tree_name": "Domination"},
    8214: {"id": 8214, "name": "Summon Aery", "tree_id": 8200, "tree_name": "Sorcery"},
    8229: {"id": 8229, "name": "Arcane Comet", "tree_id": 8200, "tree_name": "Sorcery"},
    8230: {"id": 8230, "name": "Phase Rush", "tree_id": 8200, "tree_name": "Sorcery"},
    8437: {"id": 8437, "name": "Grasp of the Undying", "tree_id": 8400, "tree_name": "Resolve"},
    8439: {"id": 8439, "name": "Aftershock", "tree_id": 8400, "tree_name": "Resolve"},
    8465: {"id": 8465, "name": "Guardian", "tree_id": 8400, "tree_name": "Resolve"},
    8369: {"id": 8369, "name": "First Strike", "tree_id": 8300, "tree_name": "Inspiration"},
}

FALLBACK_TREES: dict[int, str] = {
    8000: "Precision",
    8100: "Domination",
    8200: "Sorcery",
    8300: "Inspiration",
    8400: "Resolve",
}

STAT_SHARDS: dict[int, str] = {
    5008: "Adaptive Force",
    5005: "Attack Speed",
    5007: "Ability Haste",
    5001: "Health Scaling",
    5011: "Health",
    5010: "Move Speed",
    5013: "Tenacity & Slow Resist",
    5002: "Armor",
    5003: "Magic Resist",
}

_STAT_MOD_BASE = "https://ddragon.leagueoflegends.com/cdn/img/perk-images/StatMods"

STAT_SHARD_GRID: list[dict[str, Any]] = [
    {
        "label": "Offense",
        "items": [
            {"id": 5008, "name": "Adaptive Force", "icon_url": f"{_STAT_MOD_BASE}/StatModsAdaptiveForceIcon.png"},
            {"id": 5005, "name": "Attack Speed", "icon_url": f"{_STAT_MOD_BASE}/StatModsAttackSpeedIcon.png"},
            {"id": 5007, "name": "Ability Haste", "icon_url": f"{_STAT_MOD_BASE}/StatModsCDRScalingIcon.png"},
        ],
    },
    {
        "label": "Flex",
        "items": [
            {"id": 5008, "name": "Adaptive Force", "icon_url": f"{_STAT_MOD_BASE}/StatModsAdaptiveForceIcon.png"},
            {"id": 5010, "name": "Move Speed", "icon_url": f"{_STAT_MOD_BASE}/StatModsMovementSpeedIcon.png"},
            {"id": 5001, "name": "Health Scaling", "icon_url": f"{_STAT_MOD_BASE}/StatModsHealthScalingIcon.png"},
        ],
    },
    {
        "label": "Defense",
        "items": [
            {"id": 5011, "name": "Health", "icon_url": f"{_STAT_MOD_BASE}/StatModsHealthPlusIcon.png"},
            {"id": 5013, "name": "Tenacity & Slow Resist", "icon_url": f"{_STAT_MOD_BASE}/StatModsTenacityIcon.png"},
            {"id": 5001, "name": "Health Scaling", "icon_url": f"{_STAT_MOD_BASE}/StatModsHealthScalingIcon.png"},
        ],
    },
]


class DDragonClient:
    """Caches Data Dragon version, champions, items, and runes."""

    def __init__(self) -> None:
        self.version: str = FALLBACK_VERSION
        self.champions: dict[int, dict[str, Any]] = dict(FALLBACK_CHAMPIONS)
        self.items: dict[int, dict[str, Any]] = dict(FALLBACK_ITEMS)
        self.keystones: dict[int, dict[str, Any]] = dict(FALLBACK_KEYSTONES)
        self.runes: dict[int, dict[str, Any]] = dict(FALLBACK_KEYSTONES)
        self.trees: dict[int, str] = dict(FALLBACK_TREES)
        self.rune_trees: list[dict[str, Any]] = self._build_fallback_trees()
        self._loaded_remote: bool = False

    def _build_fallback_trees(self) -> list[dict[str, Any]]:
        by_tree: dict[int, list[dict[str, Any]]] = {tid: [] for tid in FALLBACK_TREES}
        for ks in FALLBACK_KEYSTONES.values():
            tid = int(ks["tree_id"])
            if tid in by_tree:
                by_tree[tid].append({"id": int(ks["id"]), "name": str(ks["name"]), "icon_url": ""})
        return [
            {
                "id": tid,
                "name": tname,
                "icon_url": "",
                "slots": [by_tree.get(tid, []), [], [], []],
            }
            for tid, tname in FALLBACK_TREES.items()
        ]

    def _champ_icon(self, key: str) -> str:
        return f"https://ddragon.leagueoflegends.com/cdn/{self.version}/img/champion/{key}.png"

    def _item_icon(self, item_id: int) -> str:
        return f"https://ddragon.leagueoflegends.com/cdn/{self.version}/img/item/{item_id}.png"

    async def refresh(self) -> None:
        if self._loaded_remote:
            return
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                versions_resp = await client.get("https://ddragon.leagueoflegends.com/api/versions.json")
                versions_resp.raise_for_status()
                versions = versions_resp.json()
                if versions:
                    self.version = versions[0]

                champ_resp = await client.get(
                    f"https://ddragon.leagueoflegends.com/cdn/{self.version}/data/en_US/champion.json"
                )
                champ_resp.raise_for_status()
                champ_data = champ_resp.json().get("data", {})
                parsed_champs: dict[int, dict[str, Any]] = {}
                for _, entry in champ_data.items():
                    cid = int(entry["key"])
                    parsed_champs[cid] = {
                        "id": cid,
                        "key": entry["id"],
                        "name": entry["name"],
                        "title": entry.get("title", ""),
                    }
                if parsed_champs:
                    self.champions = parsed_champs

                item_resp = await client.get(
                    f"https://ddragon.leagueoflegends.com/cdn/{self.version}/data/en_US/item.json"
                )
                item_resp.raise_for_status()
                item_data = item_resp.json().get("data", {})
                parsed_items: dict[int, dict[str, Any]] = dict(FALLBACK_ITEMS)
                for raw_id, entry in item_data.items():
                    try:
                        iid = int(raw_id)
                    except ValueError:
                        continue
                    gold = int(entry.get("gold", {}).get("total", 0))
                    tags = entry.get("tags", [])
                    into_ids = entry.get("into") or []
                    is_ornn_base = bool(into_ids) and all(int(x) >= 7000 for x in into_ids if str(x).isdigit())
                    if "Boots" in tags and gold >= 900:
                        slot_type = "boots"
                    elif (
                        300 <= gold <= 500
                        and "Consumable" not in tags
                        and iid not in EXCLUDED_STARTER_IDS
                        and ("Lane" in tags or "Jungle" in tags or iid in (1054, 1055, 1056, 3865))
                    ):
                        slot_type = "starting"
                    elif iid == 3041 or (gold >= 2000 and (not into_ids or is_ornn_base)):
                        slot_type = "completed"
                    else:
                        slot_type = "component"
                    parsed_items[iid] = {
                        "id": iid,
                        "name": entry.get("name", f"Item {iid}"),
                        "gold": gold,
                        "slot_type": slot_type,
                    }
                self.items = parsed_items
                await self._load_runes(client)
                self._loaded_remote = True
                logger.info(
                    "Loaded Data Dragon %s (%d champs, %d items, %d runes)",
                    self.version,
                    len(self.champions),
                    len(self.items),
                    len(self.runes),
                )
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning("Data Dragon refresh failed (%s); using fallback metadata %s", exc, self.version)

    async def _load_runes(self, client: httpx.AsyncClient) -> None:
        runes_resp = await client.get(
            f"https://ddragon.leagueoflegends.com/cdn/{self.version}/data/en_US/runesReforged.json"
        )
        runes_resp.raise_for_status()
        parsed_trees: dict[int, str] = dict(FALLBACK_TREES)
        parsed_keystones: dict[int, dict[str, Any]] = dict(FALLBACK_KEYSTONES)
        parsed_runes: dict[int, dict[str, Any]] = dict(FALLBACK_KEYSTONES)
        parsed_tree_list: list[dict[str, Any]] = []
        for tree in runes_resp.json():
            tree_id = int(tree["id"])
            tree_name = str(tree["name"])
            tree_icon = str(tree.get("icon", ""))
            parsed_trees[tree_id] = tree_name
            tree_slots: list[list[dict[str, Any]]] = []
            for slot_idx, slot in enumerate(tree.get("slots", [])):
                slot_runes: list[dict[str, Any]] = []
                for rune in slot.get("runes", []):
                    rid = int(rune["id"])
                    icon_path = str(rune.get("icon", ""))
                    icon_url = f"https://ddragon.leagueoflegends.com/cdn/img/{icon_path}" if icon_path else ""
                    meta = {
                        "id": rid,
                        "name": str(rune["name"]),
                        "icon_url": icon_url,
                        "tree_id": tree_id,
                        "tree_name": tree_name,
                    }
                    parsed_runes[rid] = meta
                    slot_runes.append({"id": rid, "name": str(rune["name"]), "icon_url": icon_url})
                    if slot_idx == 0:
                        parsed_keystones[rid] = meta
                tree_slots.append(slot_runes)
            parsed_tree_list.append({
                "id": tree_id,
                "name": tree_name,
                "icon_url": f"https://ddragon.leagueoflegends.com/cdn/img/{tree_icon}" if tree_icon else "",
                "slots": tree_slots,
            })
        self.trees = parsed_trees
        self.keystones = parsed_keystones
        self.runes = parsed_runes
        if parsed_tree_list:
            self.rune_trees = parsed_tree_list

    def get_champion(self, champion_id: int) -> dict[str, Any]:
        meta = self.champions.get(champion_id)
        if not meta:
            return {
                "id": champion_id,
                "key": f"Champion{champion_id}",
                "name": f"Champion {champion_id}",
                "title": "",
                "icon_url": "",
            }
        return {
            **meta,
            "icon_url": self._champ_icon(meta["key"]),
        }

    def get_item(self, item_id: int) -> dict[str, Any]:
        meta = self.items.get(item_id)
        if not meta:
            return {
                "id": item_id,
                "name": f"Item {item_id}",
                "gold": 0,
                "slot_type": "component",
                "icon_url": self._item_icon(item_id),
            }
        return {
            **meta,
            "icon_url": self._item_icon(item_id),
        }

    def get_keystone(self, keystone_id: int) -> dict[str, Any]:
        return self.keystones.get(
            keystone_id,
            self.get_rune(keystone_id),
        )

    def get_rune(self, rune_id: int) -> dict[str, Any]:
        if rune_id in self.runes:
            return self.runes[rune_id]
        if rune_id in STAT_SHARDS:
            return {"id": rune_id, "name": STAT_SHARDS[rune_id], "icon_url": "", "tree_id": 0, "tree_name": "Shard"}
        return {"id": rune_id, "name": f"Rune {rune_id}", "icon_url": "", "tree_id": 0, "tree_name": "Unknown"}

    def get_tree_name(self, tree_id: int) -> str:
        return self.trees.get(tree_id, f"Tree {tree_id}")


ddragon = DDragonClient()
