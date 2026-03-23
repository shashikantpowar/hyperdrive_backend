import json
import boto3
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from typing import Any, Dict, Optional, List
import concurrent.futures


from app_config.secrets import secrets
from utils.helper import camel_to_snake_case, snake_to_camel_case
from typing import Any, Dict, Optional, List
from sqlalchemy.sql import text
from datetime import date, datetime
from decimal import Decimal
from modules.notifications.service import NotificationService
from modules.notifications.service import ChatDispatcher
from modules.notifications.firebase_service import FirebaseService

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
        self.s3 = secrets.session.client("s3", region_name=secrets.AWS_REGION)

    def _notify(
        self,
        *,
        target_user_id: int,
        actor_user_id: int | None,
        entity_type: str,
        entity_id: int,
        action_type: str,
        title: str,
        message: str,
        redirect_url: str | None,
        send_chat: bool = True,
    ):
        notif_svc = NotificationService(self.c, actor_user_id or self.owner_user_id)

        notification_id = notif_svc.create(
            target_user_id=target_user_id,
            actor_user_id=actor_user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action_type=action_type,
            title=title,
            message=message,
            redirect_url=redirect_url,
            send_chat=send_chat,
        )
        print("🐍 File: approval/service.py | Line: 82 | _notify ~ target_user_id",target_user_id)

        if send_chat:
            dispatcher = ChatDispatcher(secrets.APP_SERVICE_ACCOUNT)
            print("🐍 File: approval/service.py | Line: 86 | _notify ~ dispatcher",dispatcher)

            row = self.c.execute(
                text(f"""
                    SELECT company_email_id
                    FROM hrms.jedi_master
                    WHERE employee_id = :uid
                """),
                {"uid": str(target_user_id)}
            ).mappings().first()

            if row and row.get("company_email_id"):
                dispatcher.send(
                    self.c,
                    notification_id=notification_id,
                    email=row["company_email_id"],
                    message=message,
                )

        # Firebase Notification
        try:
            fcm_service = FirebaseService()
            fcm_service.send_multicast(
                self.c,
                user_ids=[target_user_id],
                title=title,
                body=message,
                data={
                    "redirect_url": redirect_url or "",
                    "entity_type": str(entity_type),
                    "entity_id": str(entity_id),
                    "action_type": str(action_type)
                }
            )
        except Exception as e:
            print(f"⚠️ Failed to send Firebase notification: {e}")


    def _prune_nones(self, obj):
        if isinstance(obj, dict):
            return {k: self._prune_nones(v) for k, v in obj.items() if not (v is None and k not in ("remarks", "docuverse_link"))}
        if isinstance(obj, list):
            return [self._prune_nones(v) for v in obj if v is not None]
        return obj
    
    def _get_route_name(self, route_id: int | None):
        if not route_id:
            return None
        row = self.c.execute(
            text(f"SELECT route_name FROM {secrets.SCHEMA}.route_mast WHERE route_id = :rid"),
            {"rid": int(route_id)}
        ).mappings().first()
        return row["route_name"] if row else None

    def _get_presigned_url(self, s3_key: str) -> str | None:
        if not s3_key:
            return None
        try:
            return self.s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": secrets.HYPERDRIVE_BUCKET, "Key": s3_key},
                ExpiresIn=3600,
            )
        except Exception as e:
            print(f"Error generating presigned URL: {e}")
            return None

    def _enrich_images_with_urls(self, block: dict):
        if not block:
            return
        if "image" in block:
            img = block["image"]
            if isinstance(img, list):
                block["image"] = [self._get_presigned_url(k) for k in img if k]
            elif isinstance(img, str) and img:
                block["image"] = [self._get_presigned_url(img)]
        
    def _enrich_route_geo_and_frequency(self, block: dict):
        """Add lat/lng to stops, sink/source (both snake and camel), and normalize frequency list."""
        if not block:
            return block
        print("🐍 File: approval/service.py | Line: 65 | _enrich_route_geo_and_frequency ~ block",block)

        freq = block.get("frequency")
        print("🐍 File: approval/service.py | Line: 70 | _enrich_route_geo_and_frequency ~ freq",freq)
        if isinstance(freq, str):
            try:
                block["frequency"] = json.loads(freq)
            except Exception:
                pass

        loc_ids = set()
        stops = block.get("stops") or []
        print("🐍 File: approval/service.py | Line: 80 | _enrich_route_geo_and_frequency ~ stops",stops)
        for s in stops:
            if s.get("loc"):
                loc_ids.add(str(s["loc"]))

        for key in ("sink_dest", "sinkDest", "source_loc", "sourceLoc"):
            print("🐍 File: approval/service.py | Line: 87 | _enrich_route_geo_and_frequency ~ key",key)
            val = block.get(key)
            if val:
                loc_ids.add(str(val))

        if not loc_ids:
            return block

        placeholders = ", ".join([f":loc_{i}" for i, _ in enumerate(loc_ids)])
        params = {f"loc_{i}": str(int(float(loc))) for i, loc in enumerate(loc_ids)}

        loc_sql = text(f"""
            SELECT loc::varchar, loc_name, latitude, longitude
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE loc::varchar IN ({placeholders})
        """)
        rows = self.c.execute(loc_sql, params).mappings().all()
        print("🐍 File: approval/service.py | Line: 105 | _enrich_route_geo_and_frequency ~ rows",rows)
        loc_map = {
            str(r["loc"]): {
                "lat": r["latitude"],
                "lng": r["longitude"],
                "loc_name": r["loc_name"]
            }
            for r in rows
        }
        print("🐍 File: approval/service.py | Line: 114 | _enrich_route_geo_and_frequency ~ loc_map",loc_map)

        enriched_stops = []
        for s in stops:
            loc = str(int(float(s.get("loc"))))
            merged = dict(s)
            if loc in loc_map:
                merged.update({
                    "lat": loc_map[loc]["lat"],
                    "lng": loc_map[loc]["lng"],
                    "loc_name": loc_map[loc]["loc_name"]
                })
            enriched_stops.append(merged)

        block["stops"] = enriched_stops

        def apply_loc_latlng(key_base):
            """Handles both snake and camel versions."""
            val = block.get(key_base) or block.get(camel_to_snake_case(key_base))
            if not val:
                return
            val = str(val)
            if val in loc_map:
                block[f"{key_base}_lat"] = loc_map[val]["lat"]
                block[f"{key_base}_lng"] = loc_map[val]["lng"]

        apply_loc_latlng("sink_dest")
        apply_loc_latlng("source_loc")

        return block

    def _fetch_loc_names(self, loc_ids: List[int]) -> Dict[int, str]:
        """Batch fetch loc_name for given loc IDs."""
        if not loc_ids:
            return {}
        sql = text(f"""
            SELECT loc, loc_name
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE loc = ANY(:ids)
        """)
        rows = self.c.execute(sql, {"ids": list({int(x) for x in loc_ids})}).mappings().all()
        return {int(r["loc"]): r["loc_name"] for r in rows}

    def _normalize_stop(self, s: dict, name_map: Dict[int, str]) -> dict:
        """
        Accept a stop in either snake or camel keys and return camelCase + locName.
        Input keys supported:
        - loc
        - sequence_order / sequenceOrder
        - distance_prev / distancePrev
        - time_prev / timePrev
        - loc_name / locName  (optional; will be filled if missing)
        """
        if not isinstance(s, dict):
            return {}
        loc = s.get("loc")
        seq = s.get("sequenceOrder", s.get("sequence_order"))
        dist = s.get("distancePrev", s.get("distance_prev"))
        tprev = s.get("timePrev", s.get("time_prev"))
        loc_name = (
            s.get("locName") or
            s.get("loc_name") or
            (name_map.get(int(loc)) if loc is not None else None)
        )

        out = {
            "loc": loc,
            "sequenceOrder": seq,
            "distancePrev": dist,
            "timePrev": tprev,
        }
        if loc_name is not None:
            out["locName"] = loc_name
        return out

    def _normalize_stops_with_names(self, stops: list) -> list:
        """Normalize a list of stops (snake/camel) and inject locName."""
        if not isinstance(stops, list):
            return []
        loc_ids = [s.get("loc") for s in stops if isinstance(s, dict) and s.get("loc") is not None]
        name_map = self._fetch_loc_names([int(x) for x in loc_ids])
        return [self._normalize_stop(s, name_map) for s in stops if isinstance(s, dict)]
    
    def fetch_name(self, entity, entity_id):

        provider_table_map = {
            "contract": {"table": "contract_mast",  "col":"contract_name", "id":"contract_id" },
            "fleet": {"table": "fleet_mast", "col":"vehicle_num","id":"fleet_id" },
            "rate": {"table": "rate_mast", "col":"name","id":"rate_id" },
            "route": {"table": "route_mast", "col": "route_name","id":"route_id" },
            "trip": {"table": "trip", "col": "trip_reference","id":"trip_id" },
        }

        provider_info = provider_table_map[entity]
        table_name = provider_info["table"]
        name_col = provider_info["col"]
        id_col = provider_info["id"]

        q = text(f"""
            SELECT {name_col}
            FROM {secrets.SCHEMA}.{table_name}
            WHERE {id_col} = :eid
        """)
        res = self.c.execute(q, {"eid": entity_id}).mappings().first()
        print("🐍 File: approval/service.py | Line: 274 | fetch_name ~ res",res)
        return res.get(name_col)

    def raise_approval(
        self,
        entity_type: str,
        entity_id: int,
        action_type: str,
        payload_json: dict,
        diff_json: dict | None = None,
        approver_id: int | None = None
    ):
        et  = (entity_type or "").strip().lower()
        act = (action_type or "").strip().lower()

        payload_json = _normalize_for_json(payload_json or {})
        print("🐍 File: approval/service.py | Line: 266 | raise_approval ~ payload_json",payload_json)
        diff_json    = _normalize_for_json(diff_json or {})

        existing_pending_q = text(f"""
            SELECT id, approval_group_id, payload_json, current_data_json
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :et
              AND entity_id   = :eid
              AND action_type = :act
              AND status      = 'pending'
            ORDER BY created_at
            LIMIT 1
        """)
        existing = self.c.execute(existing_pending_q, {"et": et, "eid": entity_id, "act": act}).mappings().first()

        if existing:
            approval_id   = existing["id"]
            group_id      = existing["approval_group_id"]
            prev_payload  = existing["payload_json"] or {}
            base_snapshot = existing["current_data_json"] or {}

            merged_payload = dict(prev_payload)
            merged_payload.update(payload_json)

            recomputed_diff = self._compute_diff(base_snapshot, merged_payload)

            upd = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                   SET payload_json     = :payload,
                       diff_json        = :diff,
                       approver_id      = :approver,
                       requester_id     = :requester,
                       updated_at       = timezone('Asia/Kolkata', NOW())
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
            self.c.commit()
            print(f"🔁 Merged into existing approval #{approval_id} (group {group_id}) for {et} {entity_id}.")
            return group_id or 1

        if act == "create":
            current_data_json = {}
        else:
            current_data_json = self._get_current_data(et, entity_id) or {}
        current_data_json = _normalize_for_json(current_data_json)

        if act == "update":
            computed_diff = self._compute_diff(current_data_json, payload_json)
            if not diff_json:
                diff_json = computed_diff
            else:
                diff_json = computed_diff

        existing_group_q = text(f"""
            SELECT approval_group_id 
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :et AND entity_id = :eid
              AND status = 'pending'
            LIMIT 1
        """)
        row = self.c.execute(existing_group_q, {"et": et, "eid": entity_id}).mappings().first()

        if row and row["approval_group_id"]:
            group_id = row["approval_group_id"]
        else:
            group_id_q = text(f"SELECT COALESCE(MAX(approval_group_id), 0) + 1 FROM {secrets.SCHEMA}.approval_queue")
            group_id = self.c.execute(group_id_q).scalar() or 1

        ins = text(f"""
            INSERT INTO {secrets.SCHEMA}.approval_queue (
                entity_type, entity_id, action_type,
                payload_json, current_data_json, diff_json,
                approver_id, requester_id, status,
                approval_group_id, created_at, updated_at
            )
            VALUES (
                :et, :eid, :act,
                :payload, :current_data, :diff,
                :approver, :requester, 'pending',
                :gid, timezone('Asia/Kolkata', NOW()), timezone('Asia/Kolkata', NOW())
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
        self.c.commit()
        print(f"✅ Raised new approval for {et} {entity_id}, group {group_id}")
        name = self.fetch_name(et, entity_id)
        if et.title() in ('Contract','Rate'):
            if secrets.ENV != "PROD":
                approver_id_lst = [381260,433129,421523]
            else:
                approver_id_lst = [400983,381260,433129,421523]
        if et.title() in ('Fleet','Route','Trip','Ended-Trips'):
            if secrets.ENV != "PROD":
                approver_id_lst = [381260,433129,421523]
            else:
                approver_id_lst = [401868,381260,433129,421523]
        if approver_id_lst:
            # name = self.fetch_name(et, entity_id)
            print("🐍 File: approval/service.py | Line: 372 | raise_approval ~ approver_id",approver_id_lst)
            title = f"{et.title()} Approval Requested"
            message = f"{et.title()} {name} requires your approval"
            et_map = {"contract": "contracts","fleet": "vehicles","rate": "rates","route": "routes","trip": "adhoc","ended-trips": "ended-trips"}
            redirect_url = f"{secrets.BASE_URL}approvals/{et_map.get(et)}"
            final_message  =f"{message}\n" + f"Link: {redirect_url}"
            print("🐍 File: approval/service.py | Line: 375 | raise_approval ~ message",message)

            
            print("🐍 File: approval/service.py | Line: 377 | raise_approval ~ redirect_url",redirect_url)
            # --- PARALLEL NOTIFICATION LOGIC ---
            
            notif_svc = NotificationService(self.c, self.owner_user_id)
            dispatcher = ChatDispatcher(secrets.APP_SERVICE_ACCOUNT)
            fcm_service = FirebaseService()

            jobs = []
            for approver in approver_id_lst:
                nid = notif_svc.create(
                    target_user_id=approver,
                    actor_user_id=self.owner_user_id,
                    entity_type=et,
                    entity_id=entity_id,
                    action_type="raised",
                    title=title,
                    message=final_message,
                    redirect_url=redirect_url,
                    send_chat=True,
                    db_message=message,
                )
                
                # B. Fetch Email
                email = None
                row = self.c.execute(
                    text("SELECT company_email_id FROM hrms.jedi_master WHERE employee_id = :uid"),
                    {"uid": str(approver)}
                ).mappings().first()
                if row and row.get("company_email_id"):
                    email = row["company_email_id"]
                
                # C. Fetch Tokens
                tokens = fcm_service.get_tokens(self.c, [approver])

                jobs.append({
                    "nid": nid,
                    "email": email,
                    "tokens": tokens,
                    "approver": approver
                })

            def _safe_send_chat(email_addr, msg_content):
                local_dispatcher = ChatDispatcher(secrets.APP_SERVICE_ACCOUNT)
                local_dispatcher.send_message_only(email_addr, msg_content)

            chat_futures = {}
            fcm_futures = {}

            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                for job in jobs:
                    if job["email"]:
                        f = executor.submit(_safe_send_chat, job["email"], final_message)
                        chat_futures[f] = job

                    # FCM Task
                    if job["tokens"]:
                        f = executor.submit(
                            fcm_service.send_to_tokens, 
                            job["tokens"], 
                            title, 
                            message, 
                            {
                                "redirect_url": redirect_url or "",
                                "entity_type": str(et),
                                "entity_id": str(entity_id),
                                "action_type": "raised"
                            }
                        )
                        fcm_futures[f] = job

                # Wait for all (limit latency)
                done, not_done = concurrent.futures.wait(
                    list(chat_futures.keys()) + list(fcm_futures.keys()),
                    timeout=8 
                )

            for f, job in chat_futures.items():
                if f not in done:
                    print(f"timeout: Chat to {job['email']} timed out.")
                    continue

                try:
                    f.result() # Raises exception if failed
                    dispatcher._mark_sent(self.c, job["nid"])
                except Exception as e:
                    # print(f"Parallel Chat Error for {job['approver']}: {e}")
                    dispatcher._mark_failed(self.c, job["nid"], str(e))

            for f, job in fcm_futures.items():
                if f not in done:
                    print(f"timeout: FCM to {job['approver']} timed out.")
                    continue

                try:
                    failed_tokens = f.result()
                    if failed_tokens:
                        fcm_service._prune_invalid_tokens(self.c, failed_tokens)
                except Exception as e:
                    print(f"Parallel FCM for {job['approver']}: {e}")
                    pass

        return group_id
    
    def prune_none_changes(diff: dict) -> dict:
        """Keep only changes where both old and new are not None."""
        return {
            k: v
            for k, v in (diff or {}).items()
            if v.get("new") is not None and v.get("old") is not None
        }

    def apply_diff(self, approval_row):
        table_map = {
            "contract": "contract_mast",
            "rate": "rate_mast",
            "route": "route_mast",
            "fleet": "fleet_mast"
        }
        entity_type = approval_row["entity_type"]
        table_name = table_map.get(entity_type)
        if not table_name:
            return

        diff = approval_row["diff_json"] or {}
        diff = {k: v for k, v in diff.items()
           if v.get("new") is not None and v.get("old") is not None}        
        if not diff:
            return

        # set_expr = ", ".join([f"{k} = :{k}" for k in diff.keys()])
        # print("🐍 File: approval/service.py | Line: 346 | apply_diff ~ set_expr",set_expr)
        # update_sql = text(f"""
        #     UPDATE {secrets.SCHEMA}.{table_name}
        #     SET {set_expr}, updated_at = timezone('Asia/Kolkata', NOW())
        #     WHERE {entity_type}_id = :eid
        # """)
        # params = {**{k: v["new"] for k, v in diff.items()}, "eid": approval_row["entity_id"]}
        # self.c.execute(update_sql, params)
        # print(f"✅ Applied diff for {entity_type} {approval_row['entity_id']}")

        stops_diff = None
        if entity_type == "route" and "stops" in diff:
            stops_diff = diff.pop("stops")

        COLUMN_ALIAS_MAP = {
            "estimated_km": "est_km",
            "estimated_time": "est_time",
        }
        
        mapped_diff = {}
        for k, v in diff.items():
            actual_col = COLUMN_ALIAS_MAP.get(k, k)
            mapped_diff[actual_col] = v

        if mapped_diff:
            set_expr = ", ".join([f"{k} = :{k}" for k in mapped_diff.keys()])
            print("🐍 File: approval/service.py | Line: 346 | apply_diff ~ set_expr",set_expr)
            update_sql = text(f"""
                UPDATE {secrets.SCHEMA}.{table_name}
                SET {set_expr}, updated_at = timezone('Asia/Kolkata', NOW())
                WHERE {entity_type}_id = :eid
            """)
            params = {**{k: v["new"] for k, v in mapped_diff.items()}, "eid": approval_row["entity_id"]}
            self.c.execute(update_sql, params)
            print(f"✅ Applied diff for {entity_type} {approval_row['entity_id']}")

        if stops_diff and entity_type == "route":
            route_id = approval_row["entity_id"]
            new_stops = stops_diff.get("new", [])
            
            if new_stops:
                delete_sql = text(f"""
                    DELETE FROM {secrets.SCHEMA}.store_sequence_mast
                    WHERE route_id = :route_id
                """)
                self.c.execute(delete_sql, {"route_id": route_id})
                
                insert_sql = text(f"""
                    INSERT INTO {secrets.SCHEMA}.store_sequence_mast
                        (route_id, loc, sequence_order, distance_prev, time_prev)
                    VALUES
                        (:route_id, :loc, :sequence_order, :distance_prev, :time_prev)
                """)
                
                for stop in new_stops:
                    loc = stop.get("loc")
                    seq = stop.get("sequenceOrder", stop.get("sequence_order", stop.get("sequenceorder")))
                    dist_prev = stop.get("distancePrev", stop.get("distance_prev", stop.get("distanceprev", 0)))
                    time_prev = stop.get("timePrev", stop.get("time_prev", stop.get("timeprev", 0)))
                    
                    self.c.execute(insert_sql, {
                        "route_id": route_id,
                        "loc": int(loc) if loc is not None else None,
                        "sequence_order": int(seq) if seq is not None else None,
                        "distance_prev": float(dist_prev) if dist_prev is not None else 0,
                        "time_prev": int(float(time_prev)) if time_prev is not None else 0,
                    })
                
                print(f"✅ Applied stops update for route {route_id}: {len(new_stops)} stops")

    def _sync_rate_effective_dates(self, contract_id: int, new_from: str, new_to: str):
        """
        Align all rate cards under the contract with the new contract effective dates.
        Only updates rates that fall outside the new contract range,
        and skips any rate already under approval.
        """
        from datetime import date
        from dateutil.parser import parse

        try:
            new_from_dt = parse(new_from).date()
            new_to_dt = parse(new_to).date()
        except Exception:
            print(f"⚠️ Invalid date format for contract {contract_id}")
            return

        # Step 2: Fetch linked rates
        rate_q = text(f"""
            SELECT rate_id, effective_from::date AS rf, effective_to::date AS rt
            FROM {secrets.SCHEMA}.rate_mast
            WHERE contract_id = :cid
            -- AND COALESCE(is_active, true)
        """)
        rates = self.c.execute(rate_q, {"cid": contract_id}).mappings().all()

        for r in rates:
            rid, rf, rt = r["rate_id"], r["rf"], r["rt"]

            if rf >= new_from_dt and rt <= new_to_dt:
                continue

            pending_q = text(f"""
                SELECT 1 FROM {secrets.SCHEMA}.approval_queue
                WHERE entity_type = 'rate'
                AND entity_id = :rid
                AND status = 'pending'
                LIMIT 1
            """)
            exists = self.c.execute(pending_q, {"rid": rid}).scalar()
            if exists:
                print(f"⏩ Skipping rate {rid} (pending approval exists)")
                continue

            adj_from = max(rf, new_from_dt)
            adj_to = min(rt, new_to_dt)

            upd = text(f"""
                UPDATE {secrets.SCHEMA}.rate_mast
                SET effective_from = :ef,
                    effective_to   = :et,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE rate_id = :rid
            """)
            self.c.execute(upd, {"ef": adj_from, "et": adj_to, "rid": rid})
            print(f"🔄 Updated rate {rid} effective period → {adj_from} to {adj_to}")

        self.c.commit()    

    def _apply_adhoc_trip_resolution(self, payload_json: Dict[str, Any]):
        """
        Applies YES/NO effect **only after approval**.
        """

        adhoc_trip_id = payload_json.get("tripId")
        overlapping_ids = payload_json.get("overlappingTripIds") or []
        action = (payload_json.get("decision") or "").upper()

        if action not in ("YES", "NO", "BOTH"):
            raise Exception("Invalid adhoc_action in approval payload")

        if action == "BOTH":
            print(f"✅ Decision is BOTH: allowing trips to co-exist for adhoc trip {adhoc_trip_id}")
            return

        adhoc_q = text(f"""
            SELECT loc, sequence_order
            FROM {secrets.SCHEMA}.trip_track
            WHERE trip_id = :tid
            ORDER BY sequence_order
        """)
        adhoc_stops = self.c.execute(adhoc_q, {"tid": adhoc_trip_id}).mappings().all()

        if not adhoc_stops:
            print("⚠️ No stops found for adhoc trip:", adhoc_trip_id)
            return

        adhoc_locs = [int(r["loc"]) for r in adhoc_stops]

        if len(adhoc_locs) <= 2:
            overlapping_loc_set = set(adhoc_locs)
        else:
            overlapping_loc_set = set(adhoc_locs[1:-1])

        if not overlapping_loc_set:
            print("⚠️ No overlapping stops for adhoc trip", adhoc_trip_id)
            return

        if action == "YES":
            update_trip_adhoc_sql = text(f"""
                UPDATE {secrets.SCHEMA}.trip
                SET is_adhoc = TRUE
                WHERE trip_id = ANY(:trip_ids)
            """)
            self.c.execute(update_trip_adhoc_sql, {"trip_ids": overlapping_ids})

            update_track_sql = text(f"""
                UPDATE {secrets.SCHEMA}.trip_track
                SET is_active = False
                WHERE trip_id = :trip_id
                AND loc = ANY(:locs)
            """)

            for trip_id in overlapping_ids:
                self.c.execute(update_track_sql, {
                    "trip_id": trip_id,
                    "locs": list(overlapping_loc_set)
                })

            print("✅ Marked overlapping stops as NON_OP for trips:", overlapping_ids)

            trips_to_cancel = []
            for tid in overlapping_ids:
                active_stops_q = text(f"""
                    SELECT loc 
                    FROM {secrets.SCHEMA}.trip_track 
                    WHERE trip_id = :tid AND is_active = TRUE
                    ORDER BY sequence_order
                """)
                active_stops = [int(r["loc"]) for r in self.c.execute(active_stops_q, {"tid": tid}).mappings().all()]
                
                if len(active_stops) < 2 or (len(active_stops) == 2 and active_stops[0] == active_stops[-1]):
                    trips_to_cancel.append(tid)

            if not trips_to_cancel:
                fully_nonop_sql = text(f"""
                    SELECT trip_id
                    FROM {secrets.SCHEMA}.trip_track
                    WHERE trip_id = ANY(:trip_ids)
                    GROUP BY trip_id
                    HAVING BOOL_AND(is_active = FALSE)
                """)
                rows = self.c.execute(fully_nonop_sql, {"trip_ids": overlapping_ids}).mappings().all()
                trips_to_cancel = [int(r["trip_id"]) for r in rows]

            if not trips_to_cancel:
                return

            cancel_trip_sql = text(f"""
                UPDATE {secrets.SCHEMA}.trip
                SET trip_status = 'Cancelled',
                    is_active = FALSE,
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE trip_id = ANY(:trip_ids)
            """)

            self.c.execute(cancel_trip_sql, {"trip_ids": trips_to_cancel})

            cancelled_trip_ids = trips_to_cancel
            print("🚫 Cancelled trips (either fully non-op or meaningless loops):", cancelled_trip_ids)

            reject_approval_sql = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET status = 'rejected',
                    remarks = 'Auto-rejected: trip cancelled due to adhoc approval',
                    updated_at = timezone('Asia/Kolkata', NOW())
                WHERE entity_type = 'trip'
                AND entity_id = ANY(:trip_ids)
                AND status = 'pending'
            """)

            self.c.execute(reject_approval_sql, {"trip_ids": cancelled_trip_ids})
            print("🧹 Auto-rejected pending approvals for trips:", cancelled_trip_ids)

            active_trip_ids = list(set(overlapping_ids) - set(cancelled_trip_ids))
            if active_trip_ids:
                for tid in active_trip_ids:
                    stops_q = text(f"""
                        SELECT loc FROM {secrets.SCHEMA}.trip_track
                        WHERE trip_id = :tid AND is_active = TRUE
                        ORDER BY sequence_order
                    """)
                    stops = [int(r["loc"]) for r in self.c.execute(stops_q, {"tid": tid}).mappings().all()]
                    
                    if len(stops) < 2:
                        continue

                    total_km = 0
                    total_min = 0
                    for i in range(1, len(stops)):
                        from_l, to_l = stops[i-1], stops[i]
                        d_q = text(f"""
                            SELECT distance_google, duration_google 
                            FROM {secrets.SCHEMA}.distance_matrix 
                            WHERE from_loc = :f AND to_loc = :t 
                            LIMIT 1
                        """)
                        d_row = self.c.execute(d_q, {"f": from_l, "t": to_l}).mappings().first()
                        if d_row:
                            total_km += float(d_row["distance_google"] or 0)
                            total_min += int(d_row["duration_min"] or 0)
                    
                    self.c.execute(text(f"""
                        UPDATE {secrets.SCHEMA}.trip
                        SET nonops_rev_km = :km, 
                            nonops_rev_time = :tm,
                            updated_at = timezone('Asia/Kolkata', NOW())
                        WHERE trip_id = :tid
                    """), {"km": total_km, "tm": total_min, "tid": tid})
                print(f"📏 Recalculated metrics for trips: {active_trip_ids}")

        else:
            cancel_sql = text(f"""
                UPDATE {secrets.SCHEMA}.trip
                SET trip_status = 'NonOps', is_active = False
                WHERE trip_id = ANY(:trip_ids)
            """)

            self.c.execute(cancel_sql, {"trip_ids": overlapping_ids})

            print("❌ Cancelled overlapping trips:", overlapping_ids)
        
        
    def process_single(self, approver_id: int, approval_id: int, status: str, remarks: str = None):

        q = text(f"""
            SELECT *
            FROM {secrets.SCHEMA}.approval_queue
            WHERE id = :id
        """)
        row = self.c.execute(q, {"id": approval_id}).mappings().first()

        if not row:
            return {"error": f"Approval ID {approval_id} not found."}, 404

        current_status = (row.get("status") or "").lower()
        if current_status != "pending":
            return {"error": f"Approval ID {approval_id} is already {current_status}."}, 400

        entity_type = row["entity_type"]
        action_type = (row["action_type"] or "").lower()
        payload_json = row.get("payload_json") or {}

        if status.lower() == "approved":
            try:

                is_adhoc_legacy = payload_json.get("type") == "adhoc_trip_resolution"
                is_adhoc = payload_json.get("is_adhoc") is True
                adhoc_action = (payload_json.get("decision") or "").upper()
                is_new_adhoc = (
                    entity_type == "trip"
                    and action_type == "create"
                    and isinstance(payload_json, dict)
                    and payload_json.get("tripId") is not None
                    and payload_json.get("overlappingTripIds") is not None
                    and payload_json.get("decision") is not None
                )

                if is_new_adhoc and adhoc_action in ("YES", "NO", "BOTH"):
                    self._apply_adhoc_trip_resolution(payload_json)

                self.apply_diff(row)

                if action_type == "create":
                    table_map = {
                        "contract": "contract_mast",
                        "rate": "rate_mast",
                        "route": "route_mast",
                        "fleet": "fleet_mast",
                        "trip": "trip"
                    }
                    table_name = table_map.get(entity_type)
                    if table_name:
                        approval_status_col = "adhoc_approval_status" if entity_type == "trip" else "approval_status"
                        upd_status = text(f"""
                            UPDATE {secrets.SCHEMA}.{table_name}
                            SET {approval_status_col} = 'Approved',
                                approver_id = :approver_id,
                                updated_at = timezone('Asia/Kolkata', NOW())
                            WHERE {entity_type}_id = :eid
                        """)
                        self.c.execute(
                            upd_status,
                            {"eid": row["entity_id"], "approver_id": approver_id}
                        )

                if entity_type == "contract":
                    diff = row["diff_json"] or {}
                    if any(k in diff for k in ("effective_from", "effective_to")):
                        new_from = (diff.get("effective_from") or {}).get("new")
                        new_to = (diff.get("effective_to") or {}).get("new")

                        if not (new_from and new_to):
                            current_contract = self._get_current_data("contract", row["entity_id"], enrich=False)
                            if not new_from:
                                new_from = current_contract.get("effective_from")
                            if not new_to:
                                new_to = current_contract.get("effective_to")

                        if new_from and new_to:
                            self._sync_rate_effective_dates(row["entity_id"], new_from, new_to)

                upd = text(f"""
                    UPDATE {secrets.SCHEMA}.approval_queue
                    SET status = 'approved',
                        remarks = :remarks,
                        approver_id = :approver_id,
                        updated_at = timezone('Asia/Kolkata', NOW())
                    WHERE id = :id
                """)
                self.c.execute(
                    upd,
                    {"id": approval_id, "remarks": remarks, "approver_id": approver_id}
                )

                if entity_type == "trip" and action_type == "update":
                    update_trip_sql = text(f"""
                        UPDATE {secrets.SCHEMA}.trip t
                        SET approver_id = :approver_id,
                            manual_rev_km_approval = :a,
                            manual_rev_km_approved_at = timezone('Asia/Kolkata', NOW()),
                            tot_trip_cost = COALESCE(t.manual_rev_cost, 0) + COALESCE(t.toll_cost, rm.toll_cost, 0) + COALESCE(t.other_charges, 0)
                        FROM {secrets.SCHEMA}.route_mast rm
                        WHERE t.trip_id = :eid AND t.route_id = rm.route_id
                    """)
                    self.c.execute(
                        update_trip_sql,
                        {
                            "eid": row["entity_id"],
                            "approver_id": approver_id,
                            "a": "Approved"
                        }
                    )

                self.c.commit()
                entity_url = {
                    "contract": "contract",
                    "rate": "rate",
                    "route": "route",
                    "fleet": "fleet",
                    "trip": "trips"
                }
                et_map = {"contract": "contracts","fleet": "vehicles","rate": "rates","route": "routes","trip": "adhoc","ended-trips": "ended-trips"}
                redirect = f"{secrets.BASE_URL}{et_map.get(entity_type)}"

                self._notify(
                    target_user_id=row["requester_id"],
                    actor_user_id=approver_id,
                    entity_type=entity_type,
                    entity_id=row["entity_id"],
                    action_type="approved",
                    title=f"{entity_type.title()} Approved",
                    message=f"{entity_type.title()} {row['entity_id']} has been approved",
                    redirect_url=redirect,
                    send_chat=True,
                )                
                return {
                    "status": "approved",
                    "approvalId": approval_id,
                    "msg": f"Approval ID {approval_id} approved successfully.",
                    "entityType": entity_type,
                    "entityId": row["entity_id"]
                }, 200

            except Exception as e:
                self.c.rollback()
                print(f"❌ Failed to apply approval {approval_id}: {e}")
                return {"error": f"Error while applying approval: {str(e)}"}, 500

        elif status.lower() == "rejected":
            if row["action_type"].lower() == "create":
                entity_type = row["entity_type"]
                entity_id = row["entity_id"]
                table_map = {
                    "contract": "contract_mast",
                    "rate": "rate_mast",
                    "route": "route_mast",
                    "fleet": "fleet_mast"
                }
                table_name = table_map.get(entity_type)
                if table_name:
                    upd_status = text(f"""
                        UPDATE {secrets.SCHEMA}.{table_name}
                        SET approval_status = 'rejected',
                            approver_id = :approver_id,
                            updated_at = NOW()
                        WHERE {entity_type}_id = :eid
                    """)
                    self.c.execute(upd_status, {"eid": entity_id, "approver_id": approver_id})                

            upd = text(f"""
                UPDATE {secrets.SCHEMA}.approval_queue
                SET status = 'rejected',
                    remarks = :remarks,
                    updated_at = timezone('Asia/Kolkata', NOW()),
                    approver_id = :approver_id
                WHERE id = :id
            """)
            self.c.execute(
                upd,
                {"id": approval_id, "remarks": remarks, "approver_id": approver_id}
            )

            if entity_type == "trip" and action_type == "update":
                update_trip_sql = text(f"""
                    UPDATE {secrets.SCHEMA}.trip t
                    SET approver_id = :approver_id,
                        manual_rev_km_approval = :a,
                        manual_rev_km_approved_at = timezone('Asia/Kolkata', NOW()),
                        tot_trip_cost = COALESCE(t.nonops_rev_cost, t.actual_cost, 0) + COALESCE(rm.toll_cost, 0),
                        rev_km = COALESCE(t.manual_rev_km, t.nonops_rev_km, t.actual_km)
                    FROM {secrets.SCHEMA}.route_mast rm
                    WHERE t.trip_id = :eid AND t.route_id = rm.route_id
                """)
                self.c.execute(
                    update_trip_sql,
                    {
                        "eid": row["entity_id"],
                        "approver_id": approver_id,
                        "a": "Rejected"
                    }
                )

            self.c.commit()
            et_map = {"contract": "contracts","fleet": "vehicles","rate": "rates","route": "routes","trip": "adhoc","ended-trips": "ended-trips"}
            redirect = f"{secrets.BASE_URL}approvals/{et_map.get(entity_type)}"

            self._notify(
                target_user_id=row["requester_id"],
                actor_user_id=approver_id,
                entity_type=entity_type,
                entity_id=row["entity_id"],
                action_type="rejected",
                title=f"{entity_type.title()} Rejected",
                message=f"{entity_type.title()} {row['entity_id']} was rejected",
                redirect_url=redirect,
                send_chat=True,
            )            
            return {
                "status": "rejected",
                "approvalId": approval_id,
                "msg": f"Approval ID {approval_id} rejected.",
                "entityType": entity_type,
                "entityId": row["entity_id"]
            }, 200

        else:
            return {"error": "Invalid status — must be 'approved' or 'rejected'."}, 400

    def process_group(self, approval_group_id: str, status: str, remarks: str = None):
        try:
            entity_type, entity_id = approval_group_id.split("_", 1)
        except ValueError:
            return {"error": "Invalid approvalGroupId format. Expected: entitytype_entityid"}, 400

        q = text(f"""
            SELECT id, entity_type, entity_id, status
            FROM {secrets.SCHEMA}.approval_queue
            WHERE entity_type = :etype
              AND entity_id   = :eid::int
              AND status = 'pending'
            ORDER BY created_at
        """)
        rows = self.c.execute(q, {"etype": entity_type, "eid": entity_id}).mappings().all()
        if not rows:
            return {"error": f"No pending approvals found for group {approval_group_id}."}, 404

        processed, failed = [], []
        for r in rows:
            try:
                res, code = self.process_single(r["id"], status=status, remarks=remarks)
                if code == 200:
                    processed.append(r["id"])
                else:
                    failed.append({"id": r["id"], "error": res.get("error")})
            except Exception as e:
                failed.append({"id": r["id"], "error": str(e)})

        self.c.commit()
        total, success_count, fail_count = len(rows), len(processed), len(failed)
        result = {
            "approvalGroupId": approval_group_id,
            "entityType": entity_type,
            "entityId": int(entity_id),
            "status": status.lower(),
            "processedCount": success_count,
            "failedCount": fail_count,
            "total": total,
            "processedIds": processed,
            "failedIds": failed,
            "msg": f"✅ {success_count}/{total} approvals in group {approval_group_id} "
                   f"{'approved' if status.lower() == 'approved' else 'rejected'} successfully.",
        }
        return result, 200


    def _get_vendor_name(self, vendor_id: int | None) -> str | None:
        if vendor_id is None:
            return None
        row = self.c.execute(
            text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
            {"vid": int(vendor_id)}
        ).mappings().first()
        return row["sup_name"] if row else None

    def _get_contract_name(self, contract_id: int | None) -> str | None:
        if contract_id is None:
            return None
        row = self.c.execute(
            text(f"SELECT contract_name FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
            {"cid": int(contract_id)}
        ).mappings().first()
        return row["contract_name"] if row else None

    def _get_current_data(self, entity_type: str, entity_id: int, *, enrich: bool = True) -> Dict[str, Any]:
        et = (entity_type or "").strip().lower()

        if et == "contract":
            q = text(f"""
                SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                       dc_city, effective_from::varchar, effective_to::varchar, is_active, doc_id,
                       approval_date::varchar, created_at::varchar, updated_at::varchar
                FROM {secrets.SCHEMA}.contract_mast
                WHERE contract_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vrow = self.c.execute(
                    text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                    {"vid": snap["vendor_id"]}
                ).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        if et == "rate":
            q = text(f"""
                SELECT r.rate_id, r.contract_id, r.pri_fleet_id,
                       r.payload_capacity_min::float, r.payload_capacity_max::float,
                       r.trip_rate::float, r.per_km_rate::float, r.min_guarantee_km, r.mg_amount, r.waiting_charge_per_hour::float,
                       r.effective_from::varchar, r.effective_to::varchar, r.is_active, r.doc_id, r.name,
                       r.created_at::varchar, r.updated_at::varchar
                FROM {secrets.SCHEMA}.rate_mast r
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
                           effective_to::varchar   AS contract_effective_to
                    FROM {secrets.SCHEMA}.contract_mast
                    WHERE contract_id = :cid
                """)
                crow = self.c.execute(cq, {"cid": snap["contract_id"]}).mappings().first()
                if crow:
                    snap.update({
                        "contract_vendor_id": crow["vendor_id"],
                        "freight_method": crow["freight_method"],
                        "dc_city": crow["dc_city"],
                        "contract_effective_from": crow["contract_effective_from"],
                        "contract_effective_to": crow["contract_effective_to"],
                    })
                    if crow.get("vendor_id"):
                        vrow = self.c.execute(
                            text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                            {"vid": crow["vendor_id"]}
                        ).mappings().first()
                        snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        if et == "route":
            q = text(f"""
                SELECT route_id, route_name, est_km::float, est_time, toll_cost::float, frequency,
                       effective_from::varchar, effective_to::varchar, is_active, source_loc, sink_dest,
                       created_at::varchar, updated_at::varchar
                FROM {secrets.SCHEMA}.route_mast
                WHERE route_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich:
                sq = text(f"""
                    SELECT loc, sequence_order, distance_prev, time_prev
                    FROM {secrets.SCHEMA}.store_sequence_mast
                    WHERE route_id = :rid
                    ORDER BY sequence_order ASC
                """)
                stops = [dict(s) for s in self.c.execute(sq, {"rid": entity_id}).mappings().all()]
                snap["stops"] = stops
            return snap

        if et == "fleet":
            q = text(f"""
                SELECT fleet_id, vehicle_num, vendor_id, vehicle_type,
                       payload_wt::float, payload_vol::float, length_ft::float, width_ft::float, height_ft::float, 
                        volume_cft::float, km_type, gps_provider, gps_device_number, is_gps_enabled,
                       rc_doc_id, vehicle_category_description, maker_description, maker_model,
                       permit_number, permit_valid_upto::varchar, pucc_upto::varchar, insurance_upto::varchar, vehicle_category,
                       created_at::varchar, updated_at::varchar
                FROM {secrets.SCHEMA}.fleet_mast
                WHERE fleet_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich and snap.get("vendor_id"):
                vrow = self.c.execute(
                    text(f"SELECT sup_name FROM {secrets.MASTER_SCHEMA}.supplier WHERE supplier = :vid"),
                    {"vid": snap["vendor_id"]}
                ).mappings().first()
                snap["vendor_name"] = vrow["sup_name"] if vrow else None
            return snap

        return {}

    def _enrich_names_in_blocks(self, original: dict, updated: dict):

        if "vendorId" in original:
            try:
                vn = self._get_vendor_name(int(original["vendorId"])) if original["vendorId"] is not None else None
                if vn is not None:
                    original["vendorName"] = vn
            except Exception:
                pass
        if "vendorId" in updated:
            try:
                vn = self._get_vendor_name(int(updated["vendorId"])) if updated["vendorId"] is not None else None
                if vn is not None:
                    updated["vendorName"] = vn
            except Exception:
                pass

        if "contractId" in original:
            try:
                cn = self._get_contract_name(int(original["contractId"])) if original["contractId"] is not None else None
                if cn is not None:
                    original["contractName"] = cn
            except Exception:
                pass
        if "contractId" in updated:
            try:
                cn = self._get_contract_name(int(updated["contractId"])) if updated["contractId"] is not None else None
                if cn is not None:
                    updated["contractName"] = cn
            except Exception:
                pass
        
    def lists(self, params: dict | None = None, limit: int = 10, offset: int = 0, search: str = ""):

        params = params or {}
        user_id = params.get("user_id")
        where = ["status != 'approved'"]
        qparams: Dict[str, Any] = {}

        if params.get("user_filter"):
            where.append("requester_id = :user_id")
            qparams["user_id"] = user_id

        entity_types = params.get("entity_types")
        entity_type_param = params.get("entity_type").lower()

        if entity_type_param == "trip":
            where.append("entity_type = 'trip'")
            where.append("(payload_json->>'type') IS DISTINCT FROM 'adhoc_trip_resolution'")

        elif entity_type_param == "adhoctrip":
            entity_types = {"trip"}
            where.append("entity_type = 'trip'")
            where.append("(payload_json->>'type') = 'adhoc_trip_resolution'")

            # Filter out NonOps trips for Adhoc only
            where.append(f"""
                NOT (
                    EXISTS (
                        SELECT 1 FROM {secrets.SCHEMA}.trip t 
                        WHERE t.trip_id = approval_queue.entity_id 
                        AND t.trip_status = 'NonOps'
                    )
                )
            """)

        elif entity_type_param:
            where.append("entity_type = :entity_type")
            qparams["entity_type"] = entity_type_param
        
        if entity_types:
            where.append("entity_type IN :entity_types")
            qparams["entity_types"] = tuple(sorted(entity_types))

        # if params.get("entity_type"):
        #     where.append("entity_type = :entity_type")
        #     qparams["entity_type"] = params.get("entity_type")
            

        if params.get("status"):
            where.append("status = :status")
            qparams["status"] = params["status"]

        if params.get("vendor_id") not in (None, "", "null"):
            where.append("""
                COALESCE((payload_json->>'vendor_id')::int,
                         (current_data_json->>'vendor_id')::int) = :vendor_id
            """)
            qparams["vendor_id"] = int(params.get("vendor_id") or params.get("vendorId"))
        if params.get("freight_method"):
            where.append("""
                LOWER(COALESCE(payload_json->>'freight_method', current_data_json->>'freight_method'))
                = LOWER(:freight_method)
            """)
            qparams["freight_method"] = params.get("freight_method")

        if params.get("dc_city"):
            where.append(f"""
                (
                    (entity_type IN ('contract','rate')
                     AND LOWER(COALESCE(payload_json->>'dc_city', current_data_json->>'dc_city')) = LOWER(:dc_city))
                    OR
                    (entity_type = 'route'
                     AND EXISTS (
                        SELECT 1
                        FROM jsonb_array_elements(
                            COALESCE(
                                (payload_json->'stops'),
                                (current_data_json->'stops')
                            )
                        ) AS stop
                        JOIN {secrets.MASTER_SCHEMA}.loc l
                          ON (l.loc::text = stop->>'loc')
                        WHERE l.dc_city = :dc_city
                     ))
                )
            """)
            qparams["dc_city"] = params.get("dc_city") or params.get("dcCity")

        if search:
            where.append("""(
                COALESCE(payload_json->>'contract_name', current_data_json->>'contract_name', '') ILIKE :search
                OR COALESCE(payload_json->>'vehicle_num', current_data_json->>'vehicle_num', '') ILIKE :search
                OR COALESCE(payload_json->>'route_name', current_data_json->>'route_name', '') ILIKE :search
                OR COALESCE(payload_json->>'tripReference', payload_json->>'trip_reference', current_data_json->>'tripReference', current_data_json->>'trip_reference', '') ILIKE :search
                OR COALESCE(payload_json->>'name', current_data_json->>'name', '') ILIKE :search
                OR COALESCE(payload_json->>'trip_id', current_data_json->>'trip_id', '') ILIKE :search
            )""")
            qparams["search"] = f"%{search}%"

        # --- Vendor Filter ---
        if params.get("vendor_id") not in (None, "", "null"):
            vid = int(params.get("vendor_id") or params.get("vendorId"))
            where.append(f"""(
                -- Direct match in payload/current (Contract, Fleet directly have vendor_id)
                COALESCE((payload_json->>'vendor_id')::int, (current_data_json->>'vendor_id')::int) = :vendor_id
                
                -- Rate: Lookup via contract_id
                OR (
                    entity_type = 'rate' AND EXISTS (
                        SELECT 1 FROM {secrets.SCHEMA}.contract_mast cm 
                        WHERE cm.contract_id = COALESCE((payload_json->>'contract_id')::int, (current_data_json->>'contract_id')::int)
                        AND cm.vendor_id = :vendor_id
                    )
                )
            )""")
            qparams["vendor_id"] = vid

        # --- Freight Method Filter ---
        if params.get("freight_method"):
            fm = params.get("freight_method")
            where.append(f"""(
                -- Direct match
                LOWER(COALESCE(payload_json->>'freight_method', current_data_json->>'freight_method', '')) = LOWER(:freight_method)
                
                -- Rate: Lookup via contract_id
                OR (
                    entity_type = 'rate' AND EXISTS (
                        SELECT 1 FROM {secrets.SCHEMA}.contract_mast cm 
                        WHERE cm.contract_id = COALESCE((payload_json->>'contract_id')::int, (current_data_json->>'contract_id')::int)
                        AND LOWER(cm.freight_method) = LOWER(:freight_method)
                    )
                )
            )""")
            qparams["freight_method"] = fm

        # --- DC City Filter ---
        if params.get("dc_city"):
            dc = params.get("dc_city") or params.get("dcCity")
            where.append(f"""(
                -- Contract/Rate: Direct match or lookup
                (
                    entity_type IN ('contract', 'rate') AND (
                        LOWER(COALESCE(payload_json->>'dc_city', current_data_json->>'dc_city', '')) = LOWER(:dc_city)
                        OR (
                            entity_type = 'rate' AND EXISTS (
                                SELECT 1 FROM {secrets.SCHEMA}.contract_mast cm 
                                WHERE cm.contract_id = COALESCE((payload_json->>'contract_id')::int, (current_data_json->>'contract_id')::int)
                                AND LOWER(cm.dc_city) = LOWER(:dc_city)
                            )
                        )
                    )
                )
                -- Route: Check if ANY stop matches the DC City param (assuming param is loc ID or loc Name?)
                -- Usually filters pass IDs. If it's an ID:
                OR (
                    entity_type = 'route' AND EXISTS (
                        SELECT 1 FROM jsonb_array_elements(COALESCE(payload_json->'stops', current_data_json->'stops')) AS stop
                        WHERE (stop->>'loc') = :dc_city
                    )
                )
            )""")
            qparams["dc_city"] = str(dc)

        # --- Stops Filter (Route) ---
        if params.get("stops"):
            # Assuming 'stops' param is a loc_id to check if it exists in the route
            stop_loc = str(params.get("stops"))
            where.append("""(
                entity_type = 'route' AND EXISTS (
                    SELECT 1 FROM jsonb_array_elements(COALESCE(payload_json->'stops', current_data_json->'stops')) AS stop
                    WHERE (stop->>'loc') = :stop_loc
                )
            )""")
            qparams["stop_loc"] = stop_loc

        # --- Origin Filter (Trip/Adhoc) ---
        if params.get("origin"):
            origin = str(params.get("origin"))
            where.append("""(
                entity_type = 'trip' AND (
                    -- Standard Trip fields
                    (payload_json->>'source_loc') = :origin OR (current_data_json->>'source_loc') = :origin
                    -- Or First Stop in stops array
                    OR (
                        COALESCE(payload_json->'stops', current_data_json->'stops')->0->>'loc' = :origin
                    )
                )
            )""")
            qparams["origin"] = origin

        # --- Destination Filter (Trip/Adhoc) ---
        if params.get("destination"):
            dest = str(params.get("destination"))
            where.append("""(
                entity_type = 'trip' AND (
                    -- Standard Trip fields
                    (payload_json->>'sink_dest') = :dest OR (current_data_json->>'sink_dest') = :dest
                    -- Or Last Stop in stops array
                    OR (
                         (COALESCE(payload_json->'stops', current_data_json->'stops')->-1)->>'loc' = :dest
                    )
                )
            )""")
            qparams["dest"] = dest

        where_sql = " AND ".join(where)

        sort_by = (params.get("sort_by") or params.get("sortBy") or "").strip()
        sort_order = (params.get("sort_order") or params.get("sortOrder") or "").strip().upper()
        if sort_order not in ("ASC", "DESC"):
            sort_order = "DESC"

        if sort_by == "created_at":
            order_sql = f"created_at {sort_order}"
        elif sort_by == "updated_at":
            order_sql = f"updated_at {sort_order}"
        elif sort_by == "contract_name":
            order_sql = f"COALESCE(payload_json->>'contract_name', current_data_json->>'contract_name') {sort_order}"
        else:
            order_sql = "created_at DESC"

        # -------- Pagination --------
        qparams.update({"limit": limit, "offset": offset})

        # -------- Count --------
        count_q = text(f"""
            SELECT COUNT(*) FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
        """)
        total = int(self.c.execute(count_q, qparams).scalar() or 0)

        # -------- Data Query --------
        page_q = text(f"""
            SELECT id AS approval_id,
                   entity_type,
                   entity_id,
                   action_type,
                   remarks,
                   status,
                   created_at::varchar,
                   updated_at::varchar,
                   requester_id,
                   approver_id,
                   diff_json,
                   payload_json,
                   current_data_json
            FROM {secrets.SCHEMA}.approval_queue
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit OFFSET :offset
        """)

        rows = self.c.execute(page_q, qparams).mappings().all()
        contract_vendor_cache: Dict[int, int | None] = {}

        def _get_contract_vendor_id_cached(contract_id: int | None) -> int | None:
            if contract_id is None:
                return None
            if contract_id in contract_vendor_cache:
                return contract_vendor_cache[contract_id]
            row = self.c.execute(
                text(f"SELECT vendor_id FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
                {"cid": int(contract_id)}
            ).mappings().first()
            vid = row["vendor_id"] if row else None
            contract_vendor_cache[contract_id] = vid
            return vid

        approvals: List[Dict[str, Any]] = []

        # -------- Loop through approvals --------
        for r in rows:
            et = r["entity_type"]
            eid = r["entity_id"]
            act = (r["action_type"] or "").lower()
            cur = r["current_data_json"] or {}
            pay = r["payload_json"] or {}
            diff = r["diff_json"] or {}
            remarks = r["remarks"]

            if et == "trip" and isinstance(pay, dict) and pay.get("type") == "adhoc_trip_resolution":
                adhoc_trip_id = eid
                overlapping_ids = pay.get("overlappingTripIds") or []

                preview = self._build_adhoc_trip_preview_for_approval(
                    adhoc_trip_id=adhoc_trip_id,
                    overlapping_trip_ids=overlapping_ids,
                )

                requested = preview.get("requested_trip") or {}
                req_stops = requested.get("stops") or []

                origin_name = req_stops[0]["name"] if req_stops else None
                destination_name = req_stops[-1]["name"] if req_stops else None

                trip_route_id = preview.get("route_id") or pay.get("route_id")
                route_name = None
                trip_time = None

                if trip_route_id:
                    row = self.c.execute(
                        text("""
                            SELECT route_name, est_time
                            FROM {schema}.route_mast
                            WHERE route_id = :rid
                        """.format(schema=secrets.SCHEMA)),
                        {"rid": trip_route_id}
                    ).mappings().first()

                    if row:
                        route_name = row["route_name"]
                        trip_time = row["est_time"]

                record = {
                    "approval_id": r["approval_id"],
                    "entity_type": et,
                    "entity_id": eid,
                    "action_type": r["action_type"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "remarks": remarks,

                    "trip_id": adhoc_trip_id,
                    "trip_reference": pay.get("tripReference") or requested.get("trip_name"),
                    "trip_date": pay.get("tripDate"),
                    "origin_city": origin_name,
                    "origin_name": origin_name,
                    "destination_name": destination_name,
                    "route_id": trip_route_id,
                    "route_name": route_name,
                    "trip_time": trip_time,
                    "overlapping_trips_count": preview.get("overlapping_trips_count", 0),
                    "decision": pay.get("decision"), 
                }

                original = {}
                updated = {
                    "adhoc_payload": pay
                }

                record["original"] = self._prune_nones(original)
                record["updated"] = self._prune_nones(updated)
                record = self._prune_nones(record)
                approvals.append(record)

                continue


            record: Dict[str, Any] = {
                "approval_id": r["approval_id"],
                "entity_type": et,
                "entity_id": eid,
                "action_type": r["action_type"],
                "status": r["status"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "remarks": remarks,
            }

            vendor_id_for_name: int | None = None
            original: Dict[str, Any] = {}
            updated: Dict[str, Any] = {}

            if act == "create":
                updated = pay
                self._enrich_names_in_blocks(original, updated)
                original = self._enrich_route_geo_and_frequency(original)
                updated = self._enrich_route_geo_and_frequency(updated)

                doc_id = updated.get("doc_id")
                updated["docuverse_link"] = (
                    f"{secrets.DOCUVERSE_DASHBOARD_URL}&docId={doc_id}" if doc_id else None
                )
                record["docuverse_link"] = updated["docuverse_link"]

                cid = updated.get("contract_id")
                if cid and not updated.get("contract_name"):
                    cname_row = self.c.execute(
                        text(f"""
                            SELECT contract_name
                            FROM {secrets.SCHEMA}.contract_mast
                            WHERE contract_id = :cid
                        """),
                        {"cid": cid},
                    ).mappings().first()
                    if cname_row and cname_row.get("contract_name"):
                        updated["contract_name"] = cname_row["contract_name"]

            elif act == "update":
                recomputed_diff = self._compute_diff(cur, pay)
                if et == "trip":
                    # For trips, show all differences to provide context (e.g., Calculated vs Revised)
                    # This ensures 'original' is not empty when adding new revision fields.
                    recomputed_diff = {
                        k: v
                        for k, v in recomputed_diff.items()
                        if v["new"] is not None or v["old"] is not None
                    }
                else:
                    # For other entities, ensure we show new fields being added (old is None)
                    recomputed_diff = {
                        k: v
                        for k, v in recomputed_diff.items()
                        if v["new"] is not None
                    }

                for k, ch in recomputed_diff.items():
                    orig_key = k
                    upd_key = k
                    if et == "trip":
                        if k == "manual_rev_cost":
                            upd_key = "final_cost"
                        elif k == "manual_rev_km":
                            upd_key = "final_km"
                        elif k == "rev_km":
                            upd_key = "final_km"

                    old_val = ch.get("old")
                    new_val = ch.get("new")

                    if old_val is not None:
                        original[orig_key] = old_val
                    if new_val is not None:
                        updated[upd_key] = new_val

                if any(k in recomputed_diff for k in ("stops", "source_loc", "sink_dest", "frequency")):
                    original = self._enrich_route_geo_and_frequency(original)
                    updated = self._enrich_route_geo_and_frequency(updated)
                print(updated, "UPPPPP")
                self._enrich_names_in_blocks(original, updated)

            else:
                keys = set(pay.keys()) | set(cur.keys())
                for k in keys:
                    if cur.get(k) != pay.get(k):
                        original[k] = cur.get(k)
                        updated[k] = pay.get(k)
                self._enrich_names_in_blocks(original, updated)

            # ---- Entity-specific enrichments (contract/rate/route/fleet) ----
            if et == "contract":
                record["contract_id"] = eid
                record["contract_name"] = updated.get("contract_name") or original.get("contract_name")

                fm = updated.get("freight_method") or original.get("freight_method")
                if not fm and eid:
                    row_fm = self.c.execute(
                        text(f"SELECT freight_method FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
                        {"cid": eid},
                    ).mappings().first()
                    fm = row_fm["freight_method"] if row_fm else None
                if fm:
                    record["freight_method"] = fm

                vendor_id_for_name = updated.get("vendor_id") or original.get("vendor_id")

            elif et == "rate":
                record["rate_id"] = eid
                cid = updated.get("contract_id") or original.get("contract_id")
                route_id = updated.get("trip_rate_route_id") or original.get("trip_rate_route_id")
                if cid:
                    record["contract_id"] = cid
                    if "contract_name" not in updated and "contract_name" not in original:
                        cname_row = self.c.execute(
                            text(f"""
                                SELECT contract_name, freight_method
                                FROM {secrets.SCHEMA}.contract_mast
                                WHERE contract_id = :cid
                            """),
                            {"cid": cid},
                        ).mappings().first()
                        if cname_row:
                            record["contract_name"] = cname_row["contract_name"]
                            record["freight_method"] = cname_row["freight_method"]
                        updated["freight_method"] = cname_row["freight_method"]
                    else:
                        record["contract_name"] = updated.get("contract_name") or original.get("contract_name")

                rate_name = updated.get("name") or original.get("name")
                if not rate_name:
                    rate_row = self.c.execute(
                        text(f"SELECT name FROM {secrets.SCHEMA}.rate_mast WHERE rate_id = :rid"),
                        {"rid": eid},
                    ).mappings().first()
                    if rate_row and rate_row.get("name"):
                        rate_name = rate_row["name"]
                if rate_name:
                    record["rate_name"] = rate_name

                fm = updated.get("freight_method") or original.get("freight_method")
                if not fm and cid:
                    row_fm = self.c.execute(
                        text(f"SELECT freight_method FROM {secrets.SCHEMA}.contract_mast WHERE contract_id = :cid"),
                        {"cid": cid},
                    ).mappings().first()
                    fm = row_fm["freight_method"] if row_fm else None
                if fm:
                    record["freight_method"] = fm
                    updated["freight_method"] = fm
                if not record.get("freight_method"):
                    cname_row = self.c.execute(
                        text(f"""
                            SELECT contract_name, freight_method
                            FROM {secrets.SCHEMA}.rate_mast rm
                            INNER JOIN {secrets.SCHEMA}.contract_mast cm
                              ON cm.contract_id = rm.contract_id
                            WHERE rm.rate_id = :rid
                        """),
                        {"rid": record["rate_id"]},
                    ).mappings().first()
                    if cname_row:
                        record["contract_name"] = cname_row["contract_name"]
                        record["freight_method"] = cname_row["freight_method"]

                if route_id:
                    updated["route_name"] = self._get_route_name(route_id)
                vendor_id_for_name = (
                    updated.get("vendor_id")
                    or original.get("vendor_id")
                    or _get_contract_vendor_id_cached(cid)
                )

            elif et == "route":
                record["route_id"] = eid

                route_name = updated.get("route_name") or original.get("route_name")
                if not route_name:
                    route_row = self.c.execute(
                        text(f"SELECT route_name FROM {secrets.SCHEMA}.route_mast WHERE route_id = :rid"),
                        {"rid": eid},
                    ).mappings().first()
                    if route_row and route_row.get("route_name"):
                        route_name = route_row["route_name"]
                if route_name:
                    record["route_name"] = route_name

                if any(k in diff for k in ("stops", "source_loc", "sink_dest", "frequency")):
                    original = self._enrich_route_geo_and_frequency(original)
                    updated = self._enrich_route_geo_and_frequency(updated)

            elif et == "fleet":
                record["fleet_id"] = eid
                record["vehicle_num"] = updated.get("vehicle_num") or original.get("vehicle_num")
                vendor_id_for_name = updated.get("vendor_id") or original.get("vendor_id")

                vehicle_details = self.c.execute(
                    text(f"""
                        SELECT vehicle_details
                        FROM {secrets.SCHEMA}.vehicle_attributes va
                        WHERE va.vehicle_number = :vehicle_num
                    """),
                    {"vehicle_num": record["vehicle_num"]},
                ).mappings().first()
                if vehicle_details:
                    vd = (vehicle_details.get("vehicle_details") or {}).get("data") or {}
                    updated["vehicle_gross_weight"] = vd.get("vehicle_gross_weight")
                    updated["unladen_weight"] = vd.get("unladen_weight")

            if "contract_id" in record and not record.get("contract_name"):
                cid = record["contract_id"]
                cname_row = self.c.execute(
                    text(f"""
                        SELECT contract_name, freight_method
                        FROM {secrets.SCHEMA}.contract_mast
                        WHERE contract_id = :cid
                    """),
                    {"cid": cid},
                ).mappings().first()
                if cname_row and cname_row.get("contract_name"):
                    record["contract_name"] = cname_row["contract_name"]
                    record["freight_method"] = cname_row["freight_method"]

            # ---- Vendor name enrichment ----
            if vendor_id_for_name is not None:
                vname = self._get_vendor_name(vendor_id_for_name)
                if vname:
                    record["vendor_name"] = vname

            # ---- Finalize record ----
            self._enrich_images_with_urls(original)
            self._enrich_images_with_urls(updated)

            print("🐍 File: approval/service.py | Line: 1344 | _get_contract_vendor_id_cached ~ updated",updated)

            record["original"] = self._prune_nones(original)
            record["updated"] = self._prune_nones(updated)
            record = self._prune_nones(record)
            approvals.append(record)

        # Convert everything to camelCase (as you already do)
        camel_result = convert_keys_to_camel({"approval_list": approvals, "count": total})
        return camel_result, "success", 200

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
            # Keep only structural keys that define equality; coerce types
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
                    # preserve sequence if provided; otherwise use original index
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
                # Order-insensitive compare via sorted items representation
                return dict(sorted(out.items()))
            return v

        old_norm = {normalize_key(k): normalize_val(normalize_key(k), v)
                    for k, v in (old_dict or {}).items()
                    if normalize_key(k) not in IGNORE_KEYS}
        new_norm = {normalize_key(k): normalize_val(normalize_key(k), v)
                    for k, v in (new_dict or {}).items()
                    if normalize_key(k) not in IGNORE_KEYS}

        diff = {}
        keys = set(old_norm.keys()) | set(new_norm.keys())
        for k in keys:
            if old_norm.get(k) != new_norm.get(k):
                diff[k] = {"old": old_norm.get(k), "new": new_norm.get(k)}
        print("🐍 File: approval/service.py | Line: 1473 | normalize_val ~ diff",diff)

        return diff


    def _get_current_data(self, entity_type: str, entity_id: int, *, enrich: bool = True) -> Dict[str, Any]:
        et = (entity_type or "").strip().lower()

        if et == "contract":
            q = text(f"""
                SELECT contract_id, contract_name, vendor_id, freight_method, contract_details,
                       dc_city, effective_from::varchar, effective_to::varchar, is_active, doc_id,
                       approval_date::varchar, created_at::varchar, updated_at::varchar
                FROM {secrets.SCHEMA}.contract_mast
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
                FROM {secrets.SCHEMA}.rate_mast r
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
                    FROM {secrets.SCHEMA}.contract_mast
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
                FROM {secrets.SCHEMA}.route_mast
                WHERE route_id = :id
            """)
            row = self.c.execute(q, {"id": entity_id}).mappings().first()
            if not row:
                return {}
            snap = dict(row)
            if enrich:
                sq = text(f"""
                    SELECT loc, sequence_order, distance_prev, time_prev
                    FROM {secrets.SCHEMA}.store_sequence_mast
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
                FROM {secrets.SCHEMA}.fleet_mast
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

        return {}


    def _fetch_loc_meta(self, loc_ids: List[int]) -> Dict[int, Dict[str, Any]]:
        """
        Fetch loc_name + lat/lng for a list of loc IDs.
        Used for adhoc trip preview building.
        """
        if not loc_ids:
            return {}

        sql = text(f"""
            SELECT loc, loc_name, latitude, longitude
            FROM {secrets.MASTER_SCHEMA}.loc
            WHERE loc = ANY(:ids)
        """)
        rows = self.c.execute(sql, {"ids": list({int(x) for x in loc_ids})}).mappings().all()

        return {
            int(r["loc"]): {
                "name": r["loc_name"],
                "lat": r["latitude"],
                "lng": r["longitude"],
            }
            for r in rows
        }
    

    def _build_adhoc_trip_preview_for_approval(
        self,
        adhoc_trip_id: int,
        overlapping_trip_ids: List[int] | None,
    ) -> Dict[str, Any]:
        """
        Reconstructs a preview-like object for an ad-hoc trip:
        - requestedTrip: stops of the adhoc trip (with name + lat/lng + isOverlapping)
        - overlappingTrips: full stop list for each overlapping tripId
        - overlappingTripsCount
        """

        overlapping_trip_ids = overlapping_trip_ids or []

        trip_q = text(f"""
            SELECT t.trip_reference, t.trip_date::date, t.route_id
            FROM {secrets.SCHEMA}.trip t
            WHERE t.trip_id = :tid
        """)
        trip_row = self.c.execute(trip_q, {"tid": adhoc_trip_id}).mappings().first()
        if not trip_row:
            return {}

        trip_reference = trip_row["trip_reference"]
        trip_date = trip_row["trip_date"]
        route_id = trip_row["route_id"]

        req_q = text(f"""
            SELECT loc, sequence_order
            FROM {secrets.SCHEMA}.trip_track
            WHERE trip_id = :tid
            ORDER BY sequence_order
        """)
        req_rows = self.c.execute(req_q, {"tid": adhoc_trip_id}).mappings().all()
        requested_locs = [int(r["loc"]) for r in req_rows]

        req_len = len(requested_locs)
        if req_len <= 1:
            comp_set = set(requested_locs)
        elif req_len == 2:
            comp_set = set(requested_locs)
        else:
            comp_set = set(requested_locs[1:-1])

        overlap_rows = []
        if overlapping_trip_ids:
            over_q = text(f"""
                SELECT tt.trip_id,
                       t.trip_reference,
                       tt.loc,
                       tt.sequence_order
                FROM {secrets.SCHEMA}.trip t
                JOIN {secrets.SCHEMA}.trip_track tt
                  ON t.trip_id = tt.trip_id
                WHERE t.trip_id = ANY(:tids)
                ORDER BY tt.trip_id, tt.sequence_order
            """)
            overlap_rows = self.c.execute(
                over_q, {"tids": overlapping_trip_ids}
            ).mappings().all()

        all_loc_ids: set[int] = set(requested_locs)
        for r in overlap_rows:
            all_loc_ids.add(int(r["loc"]))

        loc_meta = self._fetch_loc_meta(list(all_loc_ids))

        requested_stops: List[Dict[str, Any]] = []
        for r in req_rows:
            loc_id = int(r["loc"])
            meta = loc_meta.get(loc_id, {})
            requested_stops.append({
                "loc": loc_id,
                "sequence_order": r["sequence_order"],
                "name": meta.get("name"),
                "lat": meta.get("lat"),
                "lng": meta.get("lng"),
                "is_overlapping": loc_id in comp_set,
            })

        trips_map: Dict[int, Dict[str, Any]] = {}
        for r in overlap_rows:
            tid = int(r["trip_id"])
            loc_id = int(r["loc"])
            meta = loc_meta.get(loc_id, {})
            stop_obj = {
                "loc": loc_id,
                "sequence_order": r["sequence_order"],
                "name": meta.get("name"),
                "lat": meta.get("lat"),
                "lng": meta.get("lng"),
                "is_overlapping": loc_id in comp_set,
            }
            if tid not in trips_map:
                trips_map[tid] = {
                    "trip_id": tid,
                    "trip_name": r["trip_reference"],
                    "stops": [],
                }
            trips_map[tid]["stops"].append(stop_obj)

        overlapping_trips = list(trips_map.values())

        preview = {
            "requested_trip": {
                "trip_name": trip_reference,
                "stops": requested_stops,
            },
            "overlapping_trips": overlapping_trips,
            "overlapping_trips_count": len(overlapping_trips),
            "trip_date": trip_date.isoformat() if hasattr(trip_date, "isoformat") else str(trip_date),
            "route_id": route_id,
        }
        return preview
