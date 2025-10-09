# services/contracts.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy import text
from sqlalchemy.engine import Row, Connection
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from app_config.secrets import secrets
from utils.helper import snake_to_camel_case
class ContractNotFound(Exception):
    pass

class ContractService:

    def __init__(self, conn: Connection, owner_user_id: int):
        self.c = conn
        self.owner_user_id = owner_user_id

    def create(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload["updated_by"] = str(self.owner_user_id)
        print("🐍 File: contract/service.py | Line: 21 | create ~ payload",payload)

        sql = text(f"""
            INSERT INTO {secrets.SCHEMA}.contract_mast
                (vendor_id, freight_method, contract_details,
                effective_from, effective_to,
                is_active, updated_by)
            VALUES
                (:vendor_id, :freight_method, :contract_details,
                :effective_from, :effective_to,
                :is_active, :updated_by)
            RETURNING contract_id, vendor_id, freight_method, contract_details,
                    approval_date::varchar, effective_from::varchar, effective_to::varchar,
                    is_active, created_at::varchar, updated_at::varchar
        """)
        
        try:
            row = self.c.execute(sql, payload).mappings().first()
            self.c.commit()
            contract = {snake_to_camel_case(k): v for k, v in row.items()} if row else {}
            return contract, 200
        
        except IntegrityError as e:
            self.c.rollback()
            if 'uniq_vendor_freight_active_contract' in str(e.orig):
                query = text(f"""
                    SELECT contract_id, vendor_id, freight_method, contract_details,
                        approval_date::varchar, effective_from::varchar, effective_to::varchar,
                        is_active, created_at::varchar, updated_at::varchar
                    FROM {secrets.SCHEMA}.contract_mast
                    WHERE vendor_id = :vendor_id
                    AND freight_method = :freight_method
                    AND is_active = TRUE
                    LIMIT 1
                """)
                existing_row = self.c.execute(query, payload).mappings().first()
                contract = {snake_to_camel_case(k): v for k, v in existing_row.items()} if existing_row else {}
                return contract, 409
            else:
                raise


    # def get(self, contract_id: int) -> Dict[str, Any]:
    #     sql = text("""
    #         SELECT contract_id, vendor_id, freight_method, contract_details,
    #                approval_date, effective_from, effective_to,
    #                s3_file_path, is_active, created_at, updated_at, updated_by
    #         FROM contract_master
    #         WHERE contract_id = :id
    #           AND is_active = TRUE
    #     """)
    #     row = self.db.execute(sql, {"id": contract_id}).mappings().first()
    #     if not row:
    #         raise ContractNotFound()
    #     return dict(row)

    def list(
        self,
        vendor_id: Optional[int] = None,
        limit: int = 10,
        offset: int = 0,
        search: str = ""
    ) -> Dict[str, Any]:

        where = ["is_active=True"]
        params: Dict[str, Any] = {}
        if vendor_id is not None:
            where.append("vendor_id = :vendor_id")
            params["vendor_id"] = vendor_id
        if search:
            where.append("sup_name ILIKE :search")
            params["search"] = f"%{search}%" 

        where_sql = " AND ".join(where)

        q = text(f"""
            SELECT contract_id, vendor_id, freight_method, contract_details,
                   approval_date::varchar, effective_from::varchar, effective_to::varchar,
                   is_active, created_at::varchar, updated_at::varchar, doc_id
            FROM {secrets.SCHEMA}.contract_mast
            WHERE {where_sql}
            ORDER BY contract_id DESC
            LIMIT :limit OFFSET :offset
        """)
        params.update({"limit": limit, "offset": offset})

        c = text(f"SELECT COUNT(*) AS c FROM {secrets.SCHEMA}.contract_mast WHERE {where_sql}")
        total = self.c.execute(c, params).scalar() or 0
        contract_list = [{snake_to_camel_case(k): v for k, v in dict(r).items()} for r in self.c.execute(q, params).mappings().all()]
        result=[{"contractList": contract_list, "count": int(total)}]
        return result , 200


    # def update(self, contract_id: int, body: Dict[str, Any]) -> Dict[str, Any]:
    #     # Only allow updating certain fields
    #     fields = {
    #         "vendor_id": body.get("vendorId"),
    #         "freight_method": (body.get("freightMethod") or "").upper() if body.get("freightMethod") else None,
    #         "contract_details": body.get("contractDetails"),
    #         "approval_date": body.get("approvalDate"),
    #         "effective_from": body.get("effectiveFrom"),
    #         "effective_to": body.get("effectiveTo"),
    #         "s3_file_path": body.get("s3Key") or body.get("s3FilePath"),
    #         "updated_by": body.get("updatedBy"),
    #     }

    #     # Build dynamic SET
    #     set_parts = []
    #     params: Dict[str, Any] = {"id": contract_id}
    #     for col, val in fields.items():
    #         if val is not None:
    #             set_parts.append(f"{col} = :{col}")
    #             params[col] = val
    #     if not set_parts:
    #         # nothing to update
    #         return self.get(contract_id)

    #     set_parts.append("updated_at = NOW()")
    #     set_sql = ", ".join(set_parts)

    #     sql = text(f"""
    #         UPDATE contract_master
    #         SET {set_sql}
    #         WHERE contract_id = :id
    #         RETURNING contract_id, vendor_id, freight_method, contract_details,
    #                   approval_date, effective_from, effective_to, s3_file_path,
    #                   is_active, created_at, updated_at, updated_by
    #     """)
    #     row = self.db.execute(sql, params).mappings().first()
    #     if not row:
    #         raise ContractNotFound()
    #     self.db.commit()
    #     return dict(row)

    # def deactivate(self, contract_id: int, updated_by: Optional[str] = None) -> None:
    #     sql = text("""
    #         UPDATE contract_master
    #         SET is_active = FALSE, updated_at = NOW(), updated_by = COALESCE(:by, updated_by)
    #         WHERE contract_id = :id AND is_active = TRUE
    #         RETURNING contract_id
    #     """)
    #     row = self.db.execute(sql, {"id": contract_id, "by": updated_by}).first()
    #     if not row:
    #         raise ContractNotFound()
    #     self.db.commit()
