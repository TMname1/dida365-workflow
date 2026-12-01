"""清单列表：设置页的「从我的清单里选」用它。

Open API 没有"分组/文件夹"的概念，只能枚举清单；
分组 ID 在这里表现为若干清单共用的 `group_id`，前端据此提示用户别填错。

已归档（`closed`）的清单**不返回**：选不了、也用不上——
同步时「全部清单」模式本来就会跳过它们，单独选一个归档清单没有意义。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.dida.client import DidaClient

router = APIRouter(prefix="/lists", tags=["lists"])


@router.get("")
def list_projects() -> list[dict]:
    with DidaClient() as client:
        projects = client.list_projects()
    return [
        {
            "id": project.get("id", ""),
            "name": project.get("name", ""),
            "group_id": project.get("groupId"),
        }
        for project in projects
        if project.get("id") and not project.get("closed")
    ]
