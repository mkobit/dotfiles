import json
import re


def load_config(path):
    with open(path) as source:
        return json.load(source)


def match_sku(text, pattern):
    return re.compile(pattern).search(text) is not None


def fetch_price(db, sku):
    return db.execute("SELECT price FROM prices WHERE sku = ?", (sku,)).fetchone()[0]


def top_items(items, limit):
    return sorted(items, key=lambda item: item["score"], reverse=True)[:limit]


def search(db, items, query, limit=10):
    found = []
    for item in items:
        config = load_config("catalog.json")
        if match_sku(item["sku"], config["sku_pattern"]) and query in item["name"]:
            found.append({**item, "price": fetch_price(db, item["sku"])})
    return top_items(found, limit)
