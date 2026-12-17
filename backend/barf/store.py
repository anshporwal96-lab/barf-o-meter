"""Where advisories and reports are saved.

On AWS (TABLE_NAME set): a DynamoDB table with partition key `pk` and sort key `sk`.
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

    def add(self, kind, item):
        with self.lock:
            data = self._load()
            item = {**item, "id": item.get("id") or uuid.uuid4().hex[:12]}
            data.setdefault(kind, []).append(item)
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            return item

    def list(self, kind):
        with self.lock:
            return self._load().get(kind, [])

    def delete(self, kind, item_id):
        with self.lock:
            data = self._load()
            data[kind] = [i for i in data.get(kind, []) if i.get("id") != item_id]
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)


class DynamoStore:
    """Items are stored as a JSON string, which avoids DynamoDB's float/Decimal quirks."""

    def __init__(self, table_name):
        import boto3
        self.table = boto3.resource("dynamodb").Table(table_name)

    def add(self, kind, item):
        item = {**item, "id": item.get("id") or uuid.uuid4().hex[:12]}
        self.table.put_item(Item={"pk": kind, "sk": item["id"], "data": json.dumps(item, ensure_ascii=False)})
        return item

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
