import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_SCENARIO_DATA = 1024 * 1024


class FingerprintMismatch(RuntimeError):
    pass


class ScenarioDefinition(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1, max_length=255)
    desc: str = Field(default="", max_length=4096)
    active: bool = False
    on_start: bool = Field(default=False, alias="onStart")
    sync: bool = False
    type: Literal["BLOCK", "LOGIC", "GLOBAL"] = "BLOCK"
    data: str = ""

    @property
    def rpc_value(self) -> dict:
        return {
            "name": self.name,
            "desc": self.desc,
            "active": self.active,
            "onStart": self.on_start,
            "sync": self.sync,
            "type": self.type,
            "data": self.data,
        }


def fingerprint(scenario: dict) -> str:
    canonical = json.dumps(
        scenario, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_data(value: str) -> None:
    if len(value.encode("utf-8")) > MAX_SCENARIO_DATA:
        raise ValueError("scenario data exceeds 1 MiB")
    if value:
        json.loads(value)


class ScenarioService:
    def __init__(self, client):
        self.client = client

    async def get(self, index: str) -> dict:
        scenario = await self.client.call(
            "scenario.get", {"index": str(index), "expand": "data"}
        )
        return {"scenario": scenario, "fingerprint": fingerprint(scenario)}

    async def create(self, definition: ScenarioDefinition, dry_run: bool = True) -> dict:
        validate_data(definition.data)
        if definition.active or definition.on_start:
            raise ValueError("create requires active=false and onStart=false")
        payload = {**definition.rpc_value, "expand": "data"}
        if dry_run:
            return {"dry_run": True, "would_create": payload}
        created = await self.client.call("scenario.create", payload)
        return {"dry_run": False, **await self.get(created["index"])}

    async def update(
        self,
        index: str,
        expected_fingerprint: str,
        definition: ScenarioDefinition,
        dry_run: bool = True,
    ) -> dict:
        validate_data(definition.data)
        current = await self.get(index)
        if current["fingerprint"] != expected_fingerprint:
            raise FingerprintMismatch("scenario changed; read it again")
        payload = {
            "index": str(index),
            **definition.rpc_value,
            "expand": "data",
        }
        if dry_run:
            return {"dry_run": True, "before": current, "would_update": payload}
        await self.client.call("scenario.update", payload)
        updated = await self.get(index)
        return {
            "dry_run": False,
            "before_fingerprint": expected_fingerprint,
            **updated,
        }

    async def delete(
        self,
        index: str,
        expected_fingerprint: str,
        confirm_name: str,
        dry_run: bool = True,
    ) -> dict:
        current = await self.get(index)
        if current["fingerprint"] != expected_fingerprint:
            raise FingerprintMismatch("scenario changed; read it again")
        if current["scenario"].get("name") != confirm_name:
            raise ValueError("confirm_name does not match scenario name")
        if dry_run:
            return {"dry_run": True, "would_delete": current}
        await self.client.call("scenario.delete", {"index": str(index)})
        return {
            "dry_run": False,
            "deleted": True,
            "index": str(index),
            "before": current,
        }
