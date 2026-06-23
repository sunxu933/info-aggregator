#!/bin/bash
# 信息聚合平台全面测试脚本
# Usage: ./run-tests.sh [backend|frontend|all]

set -e

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# 项目根目录
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
FRONTEND_DIR="$PROJECT_ROOT/frontend"

# 日志函数
log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }
log_section() { echo -e "\n${GREEN}=== $1 ===${NC}\n"; }

# 检查命令是否存在
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# 后端测试
test_backend() {
    log_section "Backend Tests"

    cd "$BACKEND_DIR"

    # 检查Python
    if ! command_exists python; then
        log_error "Python not found in PATH"
        return 1
    fi

    log_info "Python version: $(python --version)"

    # 检查虚拟环境
    if [ -z "$VIRTUAL_ENV" ]; then
        log_warn "No virtual environment detected. Activating..."
        if [ -d "venv" ]; then
            source venv/bin/activate
        else
            log_error "Virtual environment not found. Run: python -m venv venv"
            return 1
        fi
    fi

    log_info "Virtual environment: $VIRTUAL_ENV"

    # 运行单元测试
    log_section "Running Unit Tests"
    pytest tests/ -v -m unit --tb=short || true

    # 运行所有测试
    log_section "Running All Tests"
    pytest tests/ -v --tb=short || true

    # 代码覆盖率
    log_section "Generating Coverage Report"
    pytest tests/ --cov=app --cov-report=html --cov-report=term-missing || true

    log_info "Coverage report: $BACKEND_DIR/htmlcov/index.html"

    # 代码质量检查
    log_section "Code Quality Checks"

    log_info "Running Black..."
    black --check app/ tests/ || log_warn "Black formatting issues found"

    log_info "Running Ruff..."
    ruff check app/ tests/ || log_warn "Ruff lint issues found"

    log_info "Running MyPy..."
    mypy app/ || log_warn "MyPy type errors found"

    cd "$PROJECT_ROOT"
}

# 前端测试
test_frontend() {
    log_section "Frontend Tests"

    cd "$FRONTEND_DIR"

    # 检查Node.js
    if ! command_exists node; then
        log_error "Node.js not found in PATH"
        return 1
    fi

    log_info "Node version: $(node --version)"
    log_info "NPM version: $(npm --version)"

    # 检查依赖
    if [ ! -d "node_modules" ]; then
        log_warn "node_modules not found. Installing dependencies..."
        npm install
    fi

    # ESLint
    log_section "Running ESLint"
    npm run lint -- --max-warnings=0 || log_warn "ESLint issues found"

    # TypeScript检查
    log_section "TypeScript Type Check"
    npx tsc --noEmit || log_warn "TypeScript errors found"

    # 生产构建
    log_section "Production Build"
    npm run build || log_error "Build failed"

    log_info "Build output: $FRONTEND_DIR/.next"

    cd "$PROJECT_ROOT"
}

# 安全扫描
security_scan() {
    log_section "Security Scan"

    # Python依赖
    if command_exists pip-audit; then
        log_info "Scanning Python dependencies..."
        cd "$BACKEND_DIR"
        pip-audit || log_warn "Python dependency vulnerabilities found"
        cd "$PROJECT_ROOT"
    fi

    # Node依赖
    log_info "Scanning Node dependencies..."
    cd "$FRONTEND_DIR"
    npm audit --production || log_warn "Node dependency vulnerabilities found"
    cd "$PROJECT_ROOT"
}

# 主函数
main() {
    local component="${1:-all}"

    log_section "Info Aggregator Test Suite"
    log_info "Project: $PROJECT_ROOT"
    log_info "Component: $component"

    case "$component" in
        backend)
            test_backend
            ;;
        frontend)
            test_frontend
            ;;
        security)
            security_scan
            ;;
        all)
            test_backend
            test_frontend
            security_scan
            ;;
        *)
            log_error "Unknown component: $component"
            echo "Usage: $0 [backend|frontend|security|all]"
            exit 1
            ;;
    esac

    log_section "Test Complete"
    log_info "Check individual logs above for details"
}

# 运行主函数
main "$@"
