.PHONY: lint test data signal dashboard clean

# 代码质量
lint:
	uv run ruff check src/ tests/
	uv run pyright src/

format:
	uv run ruff format src/ tests/

# 测试
test:
	uv run pytest tests/ -v --tb=short

test-cov:
	uv run pytest tests/ --cov=twilight --cov-report=term-missing

# 数据
data-clean:
	uv run twilight data clean

data-quality:
	uv run twilight data quality-check

# 信号
signal:
	uv run twilight signal run

# 看板
dashboard:
	uv run streamlit run src/twilight/dashboard/app.py

# 研究
research-ic:
	uv run twilight research ic --factor=MOM_20

research-backtest:
	uv run twilight research backtest --strategy=multi_factor

# 清理
clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
