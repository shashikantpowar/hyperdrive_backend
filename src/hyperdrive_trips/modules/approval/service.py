import json
from typing import Any, Dict, Optional, List
from sqlalchemy.sql import text
import json 
from datetime import datetime, date
from config import *
from utils.funcs import *
from utils.http_response import *
from decimal import Decimal



def _json_default(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    return str(o)

def _normalize_for_json(obj):
    if isinstance(obj, dict):
        return {k: _normalize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize_for_json(v) for v in obj]
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    return obj

def to_camel_case(s: str) -> str:
    """Convert snake_case string to camelCase."""
    parts = s.split('_')
    return parts[0] + ''.join(p.capitalize() for p in parts[1:])

def convert_keys_to_camel(obj):
    """Recursively convert dict keys to camelCase."""
    if isinstance(obj, list):
        return [convert_keys_to_camel(v) for v in obj]
    elif isinstance(obj, dict):
        return {to_camel_case(k): convert_keys_to_camel(v) for k, v in obj.items()}
    else:
        return obj

class ApprovalNotFound(Exception):
    pass

class ApprovalService:
    def __init__(self, conn, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def _get_current_data(self, entity_type: str, entity_id: int, *, enrich: bool = True) -> Dict[str, Any]:
        et = (entity_type or "").strip().lower()

        if et == "contract":
            q = text(f"""
                SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                       dc_city, effective_from::varchar, effective_to::varchar, is_active, doc_id,
                       approval_date::varchar, created_at::varchar, updated_at::varchar
                FROM {HYPERDRIVE_SCHEMA}.contract_mast
                WHERE contract_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                vrow = self.c.execute(vq, {"vid": snap["vendor_id"]}).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        elif et == "rate":
            q = text(f"""
                SELECT r.rate_id, r.contract_id, r.pri_fleet_id,
                       r.payload_capacity_min::float, r.payload_capacity_max::float,
                       r.trip_rate::float, r.per_km_rate::float, r.min_guarantee_km, r.mg_amount, r.waiting_charge_per_hour::float,
                       r.effective_from::varchar, r.effective_to::varchar, r.is_active, r.doc_id, r.name,
                       r.created_at::varchar, r.updated_at::varchar
                FROM {HYPERDRIVE_SCHEMA}.rate_mast r
                WHERE r.rate_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("contract_id"):
                cq = text(f"""
                    SELECT vendor_id, freight_method, dc_city,
                           effective_from::varchar AS contract_effective_from,
                           effective_to::varchar  AS contract_effective_to
                    FROM {HYPERDRIVE_SCHEMA}.contract_mast
                    WHERE contract_id = :cid
                """)
                crow = self.c.execute(cq, {"cid": snap["contract_id"]}).mappings().first()
                if crow:
                    snap.update({
                        "contract_vendor_id": crow["vendor_id"],
                        "freight_method": crow["freight_method"],
                        "dc_city": crow["dc_city"],
                        "contract_effective_from": crow["contract_effective_from"],
                        "contract_effective_to":   crow["contract_effective_to"],
                    })
                    if crow.get("vendor_id"):
                        vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                        vrow = self.c.execute(vq, {"vid": crow["vendor_id"]}).mappings().first()
                        snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        elif et == "route":
            q = text(f"""
                SELECT route_id, route_name, est_km::float, est_time, toll_cost::float, frequency,
                       effective_from::varchar, effective_to::varchar, is_active, source_loc, sink_dest,
                       created_at::varchar, updated_at::varchar
                FROM {HYPERDRIVE_SCHEMA}.route_mast
                WHERE route_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich:
                sq = text(f"""
                    SELECT loc, sequence_order, distance_prev, time_prev
                    FROM {HYPERDRIVE_SCHEMA}.store_sequence_mast
                    WHERE route_id = :rid
                    ORDER BY sequence_order ASC
                """)
                stops = [dict(s) for s in self.c.execute(sq, {"rid": entity_id}).mappings().all()]
                snap["stops"] = stops
            return snap

        elif et == "fleet":
            q = text(f"""
                SELECT fleet_id, vehicle_num, vendor_id, vehicle_type,
                       payload_wt::float, payload_vol::float, length_ft::float, width_ft::float, height_ft::float, volume_cft::float,
                       km_type, gps_provider, gps_device_number, is_gps_enabled,
                       rc_doc_id, vehicle_category_description, maker_description, maker_model,
                       permit_number, permit_valid_upto::varchar, pucc_upto::varchar, insurance_upto::varchar, vehicle_category,
                       created_at::varchar, updated_at::varchar
                FROM {HYPERDRIVE_SCHEMA}.fleet_mast
                WHERE fleet_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vq = text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid")
                vrow = self.c.execute(vq, {"vid": snap["vendor_id"]}).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap


        elif et == "trip":
            q = text(f"""
                SELECT actual_km as final_km, actual_cost as final_cost
                FROM {HYPERDRIVE_SCHEMA}.trip
                WHERE trip_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            return snap

        return {}


    def _compute_diff(self, old_dict: dict, new_dict: dict) -> dict:
        """
        Deep diff that:
        - Ignores identical numeric/string values
        - Treats JSON-looking strings ('[ ... ]'/'{ ... }') as parsed JSON
        - Canonicalizes complex fields like stops[] and frequency[]
        - Ignores derived/view-only fields and timestamps
        """
        IGNORE_KEYS = {
            "created_at", "updated_at",
            "sink_dest_lat", "sink_dest_lng",
            "source_loc_lat", "source_loc_lng",
            # view-only keys we don't want to drive diffs
            "lat", "lng", "loc_name", "locName", "sequence_order", "sequenceOrder",
        }

        KEY_ALIASES = {
            "est_km": "estimated_km",
            "est_time": "estimated_time",
            "start_date": "effective_from",
            "end_date": "effective_to",
            "manual_rev_km": "final_km",
            "manual_rev_cost": "final_cost",
        }

        def normalize_key(k: str) -> str:
            return KEY_ALIASES.get((k or "").lower(), (k or "").lower())

        def maybe_parse_json_string(v):
            if isinstance(v, str):
                s = v.strip()
                if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
                    try:
                        return json.loads(s)
                    except Exception:
                        return v
            return v

        def canon_stop_item(d: dict) -> dict:
            if not isinstance(d, dict):
                return {}
            keep = {}
            # loc
            loc = d.get("loc")
            try:
                keep["loc"] = int(str(loc)) if loc is not None else None
            except Exception:
                keep["loc"] = str(loc) if loc is not None else None
            # timePrev
            tp = d.get("timePrev", d.get("time_prev"))
            try:
                keep["timePrev"] = int(float(tp)) if tp is not None else None
            except Exception:
                keep["timePrev"] = tp
            # distancePrev
            dp = d.get("distancePrev", d.get("distance_prev"))
            try:
                keep["distancePrev"] = float(dp) if dp is not None else None
            except Exception:
                keep["distancePrev"] = dp
            return keep

        def canon_value(key: str, v):
            v = maybe_parse_json_string(v)

            if key == "stops" and isinstance(v, list):
                canon = []
                for idx, x in enumerate(v):
                    item = canon_stop_item(x)
                    seq = x.get("sequenceOrder", x.get("sequence_order"))
                    try:
                        item["sequenceOrder"] = int(seq) if seq is not None else idx + 1
                    except Exception:
                        item["sequenceOrder"] = idx + 1
                    canon.append(item)
                # IMPORTANT: do not sort; keep order to make reordering a real diff
                return canon

            if key == "frequency" and isinstance(v, list):
                # still sort to ignore trivial order for days
                return sorted([str(x).strip() for x in v])

            return v

        def normalize_val(key: str, v):
            v = canon_value(key, v)

            if v is None:
                return None
            if isinstance(v, (int, float)):
                return round(float(v), 6)
            if isinstance(v, str):
                s = v.strip()
                try:
                    return round(float(s), 6)
                except Exception:
                    return s
            if isinstance(v, list):
                return [normalize_val(key, x) for x in v]
            if isinstance(v, dict):
                out = {}
                for k, vv in v.items():
                    nk = normalize_key(k)
                    if nk not in IGNORE_KEYS:
                        out[nk] = normalize_val(nk, vv)
                return dict(sorted(out.items()))
            return v

        old_norm = {normalize_key(k): normalize_val(normalize_key(k), v)
                    for k, v in (old_dict or {}).items()
                    if normalize_key(k) not in IGNORE_KEYS}
        print("🐍 File: approval/service.py | Line: 269 | normalize_val ~ old_norm",old_norm)
        new_norm = {normalize_key(k): normalize_val(normalize_key(k), v)
                    for k, v in (new_dict or {}).items()
                    if normalize_key(k) not in IGNORE_KEYS}

        diff = {}
        keys = set(old_norm.keys()) | set(new_norm.keys())
        for k in keys:
            if old_norm.get(k) != new_norm.get(k):
                if new_norm.get(k) != None:
                    diff[k] = {"old": old_norm.get(k), "new": new_norm.get(k)}
        return diff

    def raise_approval(
        self,
        entity_type: str,
        entity_id: int,
        action_type: str,
        payload_json: dict,
        diff_json: dict | None = None,
        approver_id: int | None = None
    ):
        print("222222")
        et  = (entity_type or "").strip().lower()
        act = (action_type or "").strip().lower()

        payload_json = _normalize_for_json(payload_json or {})
        diff_json    = _normalize_for_json(diff_json or {})

        existing_pending_q = text(f"""
            SELECT id, approval_group_id, payload_json, current_data_json
            FROM {HYPERDRIVE_SCHEMA}.approval_queue
            WHERE entity_type = :et
              AND entity_id   = :eid
              AND action_type = :act
              AND status      = 'pending'
            ORDER BY created_at
            LIMIT 1
        """)
        existing = self.c.execute(existing_pending_q, {"et": et, "eid": entity_id, "act": act}).mappings().first()
        print("🐍 File: approval/service.py | Line: 307 | raise_approval ~ entity_id",entity_id)

        if existing:
            approval_id   = existing["id"]
            group_id      = existing["approval_group_id"]
            prev_payload  = existing["payload_json"] or {}
            base_snapshot = existing["current_data_json"] or {}

            merged_payload = dict(prev_payload)
            merged_payload.update(payload_json)

            recomputed_diff = self._compute_diff(base_snapshot, merged_payload)

            upd = text(f"""
                UPDATE {HYPERDRIVE_SCHEMA}.approval_queue
                   SET payload_json     = :payload,
                       diff_json        = :diff,
                       approver_id      = :approver,
                       requester_id     = :requester,
                       updated_at       = NOW()
                 WHERE id = :id
                RETURNING approval_group_id
            """)
            self.c.execute(
                upd,
                {
                    "payload": json.dumps(merged_payload, default=_json_default),
                    "diff": json.dumps(recomputed_diff, default=_json_default),
                    "approver": approver_id,
                    "requester": self.owner_user_id,
                    "id": approval_id,
                },
            )
            print(f"🔁 Merged into existing approval #{approval_id} (group {group_id}) for {et} {entity_id}.")
            return group_id or 1

        if act == "create":
            current_data_json = {}
        else:
            current_data_json = self._get_current_data(et, entity_id) or {}
        current_data_json = _normalize_for_json(current_data_json)
        print("🐍 File: approval/service.py | Line: 349 | raise_approval ~ current_data_json",current_data_json)

        if act == "update":
            computed_diff = self._compute_diff(current_data_json, payload_json)
            if not diff_json:
                diff_json = computed_diff
            else:
                diff_json = computed_diff

        existing_group_q = text(f"""
            SELECT approval_group_id 
            FROM {HYPERDRIVE_SCHEMA}.approval_queue
            WHERE entity_type = :et AND entity_id = :eid
              AND status = 'pending'
            LIMIT 1
        """)
        row = self.c.execute(existing_group_q, {"et": et, "eid": entity_id}).mappings().first()

        if row and row["approval_group_id"]:
            group_id = row["approval_group_id"]
        else:
            group_id_q = text(f"SELECT COALESCE(MAX(approval_group_id), 0) + 1 FROM {HYPERDRIVE_SCHEMA}.approval_queue")
            group_id = self.c.execute(group_id_q).scalar() or 1

        ins = text(f"""
            INSERT INTO {HYPERDRIVE_SCHEMA}.approval_queue (
                entity_type, entity_id, action_type,
                payload_json, current_data_json, diff_json,
                approver_id, requester_id, status,
                approval_group_id, created_at, updated_at
            )
            VALUES (
                :et, :eid, :act,
                :payload, :current_data, :diff,
                :approver, :requester, 'pending',
                :gid, NOW(), NOW()
            )
            RETURNING id
        """)

        self.c.execute(ins, {
            "et": et,
            "eid": entity_id,
            "act": act,
            "payload": json.dumps(payload_json, default=_json_default),
            "current_data": json.dumps(current_data_json, default=_json_default),
            "diff": json.dumps(diff_json, default=_json_default),
            "approver": approver_id,
            "requester": self.owner_user_id,
            "gid": group_id
        })
        print(f"✅ Raised new approval for {et} {entity_id}, group {group_id}")
        return group_id
