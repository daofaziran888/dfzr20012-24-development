"""业务路由汇总：专用核验路由模块优先，其余模块共用一套资源路由，由领域服务完成分派。

main.py 按 ``module.router`` 逐个挂载，因此这里列出的是路由模块而非 router 实例。
核验专用路由（/api/verification/...）排在 resource 之前，避免被通用
/api/{module} 动态路径以 int 校验抢先拦截。
"""
from app.routers import resource, verification

ROUTERS = [verification, resource]
