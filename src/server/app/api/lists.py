"""清单列表：设置页的「从我的清单里选」用它。

Open API 没有"分组/文件夹"的概念，只能枚举清单；
分组 ID 在这里表现为若干清单共用的 `group_id`，前端据此提示用户别填错。
`closed` 就是滴答里的"已归档"：全清单模式会跳过它们。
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
            # 已归档（关闭）的清单：选「全部清单」时会被跳过
            "closed": bool(project.get("closed")),
        }
        for project in projects
        if project.get("id")
    ]
