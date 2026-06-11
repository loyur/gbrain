import asyncio
import traceback
from typing import List, Dict, Any, Callable, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime

@dataclass
class DataSource:
    """数据源配置类 - 支持参数和重试"""
    name: str
    fetch_func: Callable  # 异步获取函数
    args: Tuple[Any, ...] = ()
    kwargs: Dict[str, Any] = None
    timeout: float = 30.0
    retries: int = 0  # 重试次数

class ParallelFetcher:
    """并行数据获取器 - 支持多源并发"""
    
    def __init__(self, max_concurrent: int = 5):
        """
        初始化并行获取器
        
        Args:
            max_concurrent: 最大并发数，默认5
        """
        self.semaphore = asyncio.Semaphore(max_concurrent)
    
    async def fetch(self, sources: List[DataSource]) -> Dict[str, Any]:
        """
        并行获取所有数据源
        
        Args:
            sources: 数据源列表
            
        Returns:
            Dict[name -> result]，成功时 result 为数据，失败时 result 为 None 并有 error 字段
        """
        async def fetch_one(source: DataSource):
            """单个数据源获取（带信号量控制和重试）"""
            kwargs = source.kwargs or {}
            async with self.semaphore:
                last_error = None
                for attempt in range(source.retries + 1):
                    try:
                        result = await asyncio.wait_for(
                            source.fetch_func(*source.args, **kwargs), 
                            timeout=source.timeout
                        )
                        return {"success": True, "data": result, "error": None}
                    except asyncio.TimeoutError as e:
                        last_error = e
                        if attempt == source.retries:
                            return {"success": False, "data": None, 
                                    "error": "timeout", 
                                    "stack_trace": traceback.format_exc()}
                        await asyncio.sleep(2 ** attempt)  # 指数退避
                    except Exception as e:
                        return {"success": False, "data": None, 
                                "error": str(e), 
                                "type": type(e).__name__, 
                                "stack_trace": traceback.format_exc()}
                return {"success": False, "data": None, "error": str(last_error)}
        
        # 并发执行所有数据源获取
        results = await asyncio.gather(
            *[fetch_one(s) for s in sources],
            return_exceptions=True
        )
        
        # 整理结果
        merged = {}
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                merged[sources[i].name] = {"success": False, "data": None, "error": str(result), "stack_trace": traceback.format_exc()}
            else:
                merged[sources[i].name] = result
        
        return merged
    
    async def fetch_with_fallback(self, sources: List[DataSource], fallback: Optional[Callable] = None) -> Dict[str, Any]:
        """
        带降级策略的并行获取
        全部失败时调用 fallback
        
        Args:
            sources: 数据源列表
            fallback: 降级回调函数（可选）
            
        Returns:
            正常结果或降级结果
        """
        results = await self.fetch(sources)
        
        # 检查是否有成功的
        success_count = sum(1 for r in results.values() if r.get("success"))
        
        if success_count == 0 and fallback:
            return await fallback()
        
        return results


# 使用示例
if __name__ == "__main__":
    async def demo():
        """演示并行获取功能"""
        import random
        
        async def fetch_tushare():
            """模拟Tushare数据获取"""
            await asyncio.sleep(0.5)
            return {"price": 100.5, "volume": 1000000}
        
        async def fetch_news():
            """模拟新闻数据获取"""
            await asyncio.sleep(0.3)
            return [{"title": "News 1"}, {"title": "News 2"}]
        
        async def fetch_zsxq():
            """模拟知识星球数据获取"""
            await asyncio.sleep(0.8)
            return {"sentiment": "positive", "comments": 50}
        
        fetcher = ParallelFetcher(max_concurrent=3)
        sources = [
            DataSource("tushare", fetch_tushare, timeout=5.0),
            DataSource("news", fetch_news, timeout=5.0),
            DataSource("zsxq", fetch_zsxq, timeout=5.0),
        ]
        
        results = await fetcher.fetch(sources)
        print("Results:", results)
        
        # 测试全部失败时的降级
        async def fallback():
            return {"fallback": True}
        
        bad_sources = [
            DataSource("fail1", lambda: (_ for _ in ()).throw(Exception("error")), timeout=1.0),
        ]
        results_with_fallback = await fetcher.fetch_with_fallback(bad_sources, fallback)
        print("With fallback:", results_with_fallback)
    
    asyncio.run(demo())
