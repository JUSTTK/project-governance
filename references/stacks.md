# 九种技术栈的取证与验证

每种技术栈都要从一条路径追到测试或实际消费者，并确认**单文件/单用例快速验证命令**与全量 CI 门禁。先使用仓库现成的构建脚本与 CI。下列命令是查找线索，按项目版本、目标平台与副作用筛选，未经核实不写成项目要求。测试和构建可以执行仓库代码。

## Vue

- 依据 `package.json` 依赖、入口、单文件组件及构建插件区分 Vue、Nuxt、版本与渲染模式。确认组合式或选项式 API、状态所有者、跨应用入口。TSX 也能属于 Vue。
- 选一次异步交互，检查 watch 的清理、过期响应、组件卸载、焦点与错误反馈。媒体或长连接场景补查重复挂载、后台恢复与销毁。
- 从锁文件、`packageManager` 和工作区命令确定包管理器。查类型检查是否实际覆盖 `.vue`，行为测试是否覆盖失败或取消，确认单文件快速运行命令（如 `vitest run <file>`）与 `vue-tsc`、`biome`/`eslint`/`oxlint` 实际门禁。

## React

- 依据 `react`、`react-dom`、React Native、Next 等依赖与真实入口区分运行环境。核对路由约定、状态归属、客户端与服务端边界。JSX 文件扩展名不足以确认 React。
- 跟踪一次渲染到请求返回，检查 Effect 清理、旧闭包、重复挂载、并发请求与 hydration 的一致性。区分开发模式重复执行与生产行为。
- 核实类型检查、Hooks 规则、测试渲染环境、交互测试、防过度 Mock 内部实现与实际构建脚本。不要把浏览器测试要求照搬给原生客户端。

## Go

- 检查 `go.work`、各 `go.mod`、`toolchain`、构建标签、生成代码和 `internal` 边界。梳理入口、接口消费方、存储及外部调用。工作区根不一定是有效模块。
- 核实 `context` 传播、错误包装、goroutine 退出、资源关闭及有界并发。抽查超时、调用方取消、重复关闭与并发测试。
- 从 CI 确认模块目录和平台。常见候选为单测 `go test ./pkg/... -run TestX`、全量 `go test ./...`、`go vet ./...`、`golangci-lint`（含 `depguard` 依赖边界）、`govulncheck`。对解析/协议边界核实是否配置 `go test -fuzz` 与 `-race` 竞态检测；不要以 `go mod tidy` 作为只读审计。

## Java

- 核对 `pom.xml`、父 POM 或 Gradle settings、版本目录（`libs.versions.toml`）、JDK toolchain、wrapper、子模块和真实源码。Gradle 也可能用于 Kotlin 或 Android。
- 跟踪入口到服务和持久化层，核对事务与代理调用边界、异常转换、线程池、连接释放、迁移及序列化兼容。按项目使用的框架判断。
- 查 CI 的 Maven `test`/`verify` 或 Gradle `test`/`check` 任务、profile、单类测试参数（`-Dtest=` / `--tests`）和集成测试（`*IT.java`）环境。核查 `ArchUnit`/Checkstyle/SpotBugs/PITest（变异测试）、`skipTests`、过滤器和空测试集。wrapper 可能下载工具或插件。

## Kotlin

- 确认真实 `.kt` 源文件（不要仅凭 `build.gradle.kts` 认定 Kotlin 项目）。区分 JVM 后端、Android 与 Kotlin Multiplatform（KMP）目标及源码集边界。
- 跟踪一次协程调用链，核实结构化并发（`CoroutineScope` 生命周期）、取消传播（勿吞 `CancellationException`）、调度器注入（支持 `TestDispatcher` 密闭测试）、平台类型空安全边界及序列化契约。
- 核实 Gradle `test` / `check`、单测 `--tests`、静态分析（`detekt`、`ktlint`）、二进制兼容检查（Binary Compatibility Validator）及 CI 实际运行的任务与变体。

## Rust

- 核对 `Cargo.toml`（workspace 成员、features、MSRV `rust-version`）、`Cargo.lock`（应用应提交、库按约定核实）、`build.rs` 与宏生成代码。区分库 crate、二进制 crate 与 `no_std`/FFI 目标。
- 跟踪所有权、异步任务取消安全（cancel safety）、锁跨 `.await` 风险、`unwrap()`/`expect()` 在生产路径的使用边界、以及每处 `unsafe` 块的 `SAFETY` 不变量说明。
- 从 CI 确认 `cargo test`（含单测 `cargo test <filter>` 与 `--all-features`）、`cargo clippy --all-targets`、`cargo fmt --check`、`cargo-audit`/`cargo-deny` 供应链审计；对解析器和 `unsafe` 边界核实 `proptest`、`cargo-fuzz` 或 `miri`。

## C

- 用 `.c` 文件与真实编译命令确认 C 模块，从 `Makefile`、CMake、Meson、交叉编译配置或 `compile_commands.json` 核对目标、方言、标准版本与告警策略（`-Wall -Wextra -Werror`）。不要用 `.h` 或 `CMakeLists.txt` 单独认定 C。大写 `.C` 按常见 C++ 惯例初筛，显式指定语言时以编译器实际参数为准。
- 选择一次输入解析或设备读写，跟踪缓冲区长度、有效容量、终止符、有符号与无符号转换、动态分配与所有权转移。查每条提前返回与清理路径，包含部分初始化、失败重试和重复销毁。并发访问时核实互斥、原子性与线程结束顺序。
- 按现有测试框架检查空输入、边界值、截断、短读写及分配失败的行为断言。查 CI 实际使用的构建目标、静态分析（`clang-tidy`/`cppcheck`）、内存/未定义行为检查（ASan/UBSan/TSan/Valgrind）与模糊测试（`libFuzzer`），区分宿主机与目标板验证。不要默认运行 `make`、下载交叉工具链或烧写设备。
- C 与 C++ 混编时按目标区分语言模式，核实头文件的 `extern "C"` 链接约定、结构体布局、回调生命周期、配对分配与释放函数。纯 C 模块无需套用 RAII 或异常约束。

## C++

- 检查 `CMakeLists.txt`、`CMakePresets.json`、Meson、Make、Bazel 或解决方案、编译器、目标和标准版本。CMake 清单本身不能证明使用 C++。手工补查头文件库、嵌套目标、平台宏和依赖管理器。
- 跟踪对象所有权和线程切换，关注 RAII、悬空视图（`string_view`/`span`）、析构顺序、异常边界、ABI 与资源释放。核实现有 Sanitizer（ASan/UBSan/TSan）、`clang-tidy` 或 Fuzz 策略。
- 查项目实际 preset、构建目录与测试注册（含 `*_unittest.cc`），区分配置、编译和运行。优先复用现成测试目标或 `ctest --test-dir <dir> -R <pattern>` 单测入口，检查零用例情况。禁止猜测生产构建目录。

## Python

- 核对 `pyproject.toml` 中工具节、`requires-python`、依赖锁（`uv.lock`/`poetry.lock`/`pdm.lock`）、`tox`、`requirements` 与包入口。区分仅配置格式工具和真正的 Python 服务。单个辅助脚本不代表全仓使用 Python。
- 跟踪输入验证、异常传递、上下文管理器、异步取消、可变默认参数及导入副作用。核实测试使用的数据库、网络替身、临时目录、时钟冻结（密闭性）和资源回收。
- 从现有虚拟环境及 CI 选择 `python -m pytest`（含单测 `-k`）、`unittest`、`ruff`、`mypy`/`pyright`、`bandit`/`pip-audit`、`import-linter` 与属性测试 `Hypothesis`。确认插件和覆盖范围，不自动创建环境或安装包。

## 混合项目与跨端契约

分别记录模块路径、语言证据、命令工作目录和依赖图。验证跨端的契约或数据边界，例如前端请求 $\rightarrow$ 服务 DTO $\rightarrow$ 存储迁移，核查是否用契约与破坏性变更工具保护边界（如 Protobuf `buf breaking`、OpenAPI `oasdiff`、GraphQL schema check、Pact、JSON Schema 校验）。根规则只放共享政策与变更影响。扫描器按最近清单归属文件，可能把辅助脚本或子目标分错；遇到多锁文件、目录级构建或同一目录多个语言时用真实 CI 和依赖关系修正人工结论。
