"""Where watched trips, advisories and reports are saved.

On AWS (TABLE_NAME set): a DynamoDB table with partition key `pk` and sort key `sk`. It also holds the forecast
cache that every Lambda server shares (pk "cache"), so a burst of visitors fetches each forecast once.
Locally: a JSON file, so the app runs without any AWS account.
"""
import json
import os
import threading
import uuid


class JsonFileStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def _save(self, data):
        """Write to a temporary file first, so a crash halfway can't lose saved trips."""
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def add(self, kind, item, expires_in=None):     # expires_in: only DynamoDB deletes items by itself
        with self.lock:
            data = self._load()
            item = {**item, "id": item.get("id") or uuid.uuid4().hex[:12]}
            data.setdefault(kind, []).append(item)
            self._save(data)
            return item

    def get(self, kind, item_id):
        return next((i for i in self.list(kind) if i.get("id") == item_id), None)

    def update(self, kind, item):
        """Save changes to an item that still exists. Returns False if it was deleted meanwhile."""
        with self.lock:
            data = self._load()
            for n, old in enumerate(data.get(kind, [])):
                if old.get("id") == item["id"]:
                    data[kind][n] = item
                    self._save(data)
                    return True
            return False

    def list(self, kind):
        with self.lock:
            return self._load().get(kind, [])

    def delete(self, kind, item_id):
        with self.lock:
            data = self._load()
            data[kind] = [i for i in data.get(kind, []) if i.get("id") != item_id]
            self._save(data)


class DynamoStore:
    """Items are stored as a JSON string, which avoids DynamoDB's float/Decimal quirks."""

    def __init__(self, table_name):
        import boto3
        self.table = boto3.resource("dynamodb").Table(table_name)

    def add(self, kind, item, expires_in=None):
        """expires_in (seconds): DynamoDB deletes the item by itself after that (TTL on `expires`)."""
        import time
        item = {**item, "id": item.get("id") or uuid.uuid4().hex[:12]}
        row = {"pk": kind, "sk": item["id"], "data": json.dumps(item, ensure_ascii=False)}
        if expires_in:
            row["expires"] = int(time.time() + expires_in)
        self.table.put_item(Item=row)
        return item

    def get(self, kind, item_id):
        found = self.table.get_item(Key={"pk": kind, "sk": item_id}).get("Item")
        return json.loads(found["data"]) if found else None

    def update(self, kind, item):
        """Save changes to an item that still exists. Returns False if it was deleted meanwhile."""
        from boto3.dynamodb.conditions import Attr
        try:
            self.table.put_item(Item={"pk": kind, "sk": item["id"], "data": json.dumps(item, ensure_ascii=False)},
                                ConditionExpression=Attr("pk").exists())
            return True
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def list(self, kind):
        from boto3.dynamodb.conditions import Key
        items, kwargs = [], {"KeyConditionExpression": Key("pk").eq(kind)}
        while True:
            resp = self.table.query(**kwargs)
            items += [json.loads(i["data"]) for i in resp.get("Items", [])]
            if "LastEvaluatedKey" not in resp:
                return items
            kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]

    def delete(self, kind, item_id):
        self.table.delete_item(Key={"pk": kind, "sk": item_id})

    # ---- a cache every server shares: one Lambda's forecast serves the others ----
    CACHE_PK = "cache"

    def cache_get(self, keys):
        """{key: (saved_at, value)} for the keys found. Values are stored zlib-compressed."""
        import zlib
        client = self.table.meta.client      # a resource's client converts Python values to DynamoDB types itself
        out, pending = {}, [{"pk": self.CACHE_PK, "sk": k} for k in dict.fromkeys(keys)]
        for _ in range(3):
            todo, pending = pending, []
            for i in range(0, len(todo), 100):
                resp = client.batch_get_item(RequestItems={self.table.name: {
                    "Keys": todo[i:i + 100], "ProjectionExpression": "sk, saved_at, val"}})
                for it in resp.get("Responses", {}).get(self.table.name, []):
                    raw = it["val"].value if hasattr(it["val"], "value") else it["val"]
                    out[it["sk"]] = (float(it["saved_at"]), json.loads(zlib.decompress(raw)))
                pending += resp.get("UnprocessedKeys", {}).get(self.table.name, {}).get("Keys", [])
            if not pending:
                break
        return out

    def cache_put(self, entries, keep_seconds):
        """entries: {key: (saved_at, value)}. Items delete themselves (DynamoDB TTL on `expires`)."""
        import zlib
        with self.table.batch_writer(overwrite_by_pkeys=["pk", "sk"]) as batch:
            for k, (at, value) in entries.items():
                batch.put_item(Item={"pk": self.CACHE_PK, "sk": k, "saved_at": int(at),
                                     "expires": int(at + keep_seconds),
                                     "val": zlib.compress(json.dumps(value, separators=(",", ":")).encode(), 6)})


_store = None


def get_store():
    global _store
    if _store is None:
        table = os.environ.get("TABLE_NAME")
        if table:
            _store = DynamoStore(table)
        else:
            default = os.path.join(os.path.dirname(__file__), "..", "..", ".data", "store.json")
            _store = JsonFileStore(os.environ.get("LOCAL_STORE_PATH", os.path.abspath(default)))
    return _store
