from flask import Flask, render_template, request, jsonify
import ast
import time
app = Flask(__name__)
MAX_ITERATIONS = 200_000
MAX_EXEC_SECONDS = 3.0
MAX_CODE_LENGTH = 10000
class EvalError(Exception):
    pass
class InputRequest(Exception):
    def __init__(self, prompt="Введите:"):
        self.prompt = prompt
class SibirInterpreter:
    def __init__(self):
        self.vars = {}
        self.output = ""
        self.input_list = []
        self.input_idx = 0
        self.iter_count = 0
        self.start_time = None
    def run(self, code, inputs=None):
        if inputs is None:
            inputs = []
        if len(code) > MAX_CODE_LENGTH:
            raise RuntimeError("Код слишком большой")
       
        self.vars = {}
        self.output = ""
        self.input_list = list(inputs)
        self.input_idx = 0
        self.iter_count = 0
        self.start_time = time.time()
       
        lines = [ln.rstrip() for ln in code.splitlines()]
        i = 0
        while i < len(lines):
            self._check_limits()
            offset = self.execute_line(lines, i)
            i += offset
        return self.output
    def execute_line(self, lines, idx):
        raw = lines[idx]
        line = raw.strip()
       
        if not line or line.startswith('#'):
            return 1
           
        if line.startswith("si.program"):
            return 1
           
        if line.startswith("si.print"):
            expr = line[len("si.print"):].strip()
            if expr.startswith("(") and expr.endswith(")"):
                expr = expr[1:-1].strip()
            val = self.eval_expr_safe(expr)
            self.output += str(val) + "\n"
            return 1
           
        if line.startswith("si.let "):
            rest = line[len("si.let "):].strip()
            if "=" in rest:
                name, expr = [x.strip() for x in rest.split("=", 1)]
                self._check_valid_varname(name)
                self.vars[name] = self.eval_expr_safe(expr)
            else:
                name = rest.strip()
                if name:
                    self._check_valid_varname(name)
                    self.vars[name] = None
            return 1
           
        if "=" in line and not line.startswith("si."):
            name, expr = [x.strip() for x in line.split("=", 1)]
            self._check_valid_varname(name)
            self.vars[name] = self.eval_expr_safe(expr)
            return 1
           
        if line.startswith("si.input"):
            expr = line[len("si.input"):].strip()
            if expr.startswith("(") and expr.endswith(")"):
                expr = expr[1:-1].strip()
            prompt = ""
            if expr:
                if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
                    prompt = expr[1:-1]
                else:
                    try:
                        prompt = str(self.eval_expr_safe(expr))
                    except EvalError:
                        prompt = expr
            prompt = (prompt + " ") if prompt else ""
           
            if self.input_idx < len(self.input_list):
                val = self.input_list[self.input_idx]
                self.input_idx += 1
                self.output += prompt + str(val) + "\n"
                return 1
            else:
                raise InputRequest(prompt or "Введите:")
               
        if line.startswith("si.while "):
            cond = line[len("si.while "):].strip()
            end_idx = self._find_matching_end(lines, idx)
            if end_idx is None:
                raise RuntimeError("Missing si.end for si.while")
            body = lines[idx+1:end_idx]
            loop_iter = 0
            while True:
                self._check_limits()
                cond_val = self.eval_expr_safe(cond)
                if not bool(cond_val):
                    break
                self._execute_block(body)
                loop_iter += 1
                if loop_iter > MAX_ITERATIONS:
                    raise RuntimeError("Превышен лимит итераций в цикле")
            return (end_idx - idx) + 1
           
        if line.startswith("si.if "):
            end_idx = self._find_matching_end(lines, idx)
            if end_idx is None:
                raise RuntimeError("Missing si.end for si.if")
            branches = self._collect_if_branches(lines, idx, end_idx)
            for kind, cond_expr, body in branches:
                if kind in ("if", "elif"):
                    if bool(self.eval_expr_safe(cond_expr)):
                        self._execute_block(body)
                        break
                else:
                    self._execute_block(body)
                    break
            return (end_idx - idx) + 1
           
        if line in ("si.end", "si.excl)"):
            return 1
           
        self.output += f"[неизвестно] {line}\n"
        return 1
    def _execute_block(self, block_lines):
        i = 0
        while i < len(block_lines):
            self._check_limits()
            offset = self.execute_line(block_lines, i)
            i += offset
    def _find_matching_end(self, lines, start_idx):
        depth = 0
        i = start_idx + 1
        while i < len(lines):
            t = lines[i].strip()
            if t.startswith(("si.if ", "si.while ")):
                depth += 1
            elif t == "si.end":
                if depth == 0:
                    return i
                depth -= 1
            i += 1
        return None
    def _collect_if_branches(self, lines, start_idx, end_idx):
        branches = []
        i = start_idx
        header = lines[i].strip()
        cond = header[len("si.if "):].strip()
        i += 1
        body_start = i
        depth = 0
        while i < end_idx:
            t = lines[i].strip()
            if t.startswith(("si.if ", "si.while ")):
                depth += 1
                i += 1
                continue
            if t == "si.end":
                if depth > 0:
                    depth -= 1
                    i += 1
                    continue
                branches.append(("if", cond, lines[body_start:i]))
                return branches
            if depth == 0 and t.startswith("si.elif "):
                branches.append(("if", cond, lines[body_start:i]))
                cond = t[len("si.elif "):].strip()
                i += 1
                body_start = i
                continue
            if depth == 0 and t == "si.else":
                branches.append(("if", cond, lines[body_start:i]))
                i += 1
                body_start = i
                j = i
                depth2 = 0
                while j < end_idx:
                    tt = lines[j].strip()
                    if tt.startswith(("si.if ", "si.while ")):
                        depth2 += 1
                    elif tt == "si.end":
                        if depth2 == 0:
                            break
                        depth2 -= 1
                    j += 1
                branches.append(("else", None, lines[body_start:j]))
                return branches
            i += 1
        branches.append(("if", cond, lines[body_start:end_idx]))
        return branches
    def _check_limits(self):
        self.iter_count += 1
        if self.iter_count > MAX_ITERATIONS:
            raise RuntimeError("Превышен общий лимит итераций")
        if (time.time() - self.start_time) > MAX_EXEC_SECONDS:
            raise RuntimeError("Превышено максимально допустимое время выполнения")
    def _check_valid_varname(self, name):
        if not name:
            raise EvalError("Пустое имя переменной")
        if name.startswith("__"):
            raise EvalError("Недопустимое имя переменной")
    def eval_expr_safe(self, expr):
        expr = (expr or "").strip()
        if expr == "":
            return ""
        if expr in self.vars:
            return self.vars[expr]
        try:
            node = ast.parse(expr, mode='eval').body
            return self._eval_ast_safe(node)
        except InputRequest:
            raise
        except EvalError:
            raise
        except Exception as e:
            raise EvalError(f"Невозможно вычислить выражение: {expr}") from e
    def _eval_ast_safe(self, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            name = node.id
            if name in self.vars:
                return self.vars[name]
            raise EvalError(f"Неизвестная переменная: {name}")
        if isinstance(node, ast.UnaryOp):
            operand = self._eval_ast_safe(node.operand)
            if isinstance(node.op, ast.USub):
                return -operand
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.Not):
                return not operand
            raise EvalError("Unsupported unary operator")
        if isinstance(node, ast.BinOp):
            left = self._eval_ast_safe(node.left)
            right = self._eval_ast_safe(node.right)
            if isinstance(node.op, ast.Add):
                if isinstance(left, str) or isinstance(right, str):
                    return str(left) + str(right)
                try:
                    return left + right
                except:
                    raise EvalError("Невозможно выполнить сложение для данных типов")
            if isinstance(node.op, ast.Sub):
                try:
                    return left - right
                except:
                    raise EvalError("Невозможно выполнить вычитание для данных типов")
            if isinstance(node.op, ast.Mult):
                try:
                    return left * right
                except:
                    raise EvalError("Невозможно выполнить умножение для данных типов")
            if isinstance(node.op, ast.Div):
                try:
                    return left / right
                except:
                    raise EvalError("Невозможно выполнить деление для данных типов")
            raise EvalError("Unsupported binary operator")
        if isinstance(node, ast.Compare):
            left = self._eval_ast_safe(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = self._eval_ast_safe(comp)
                if isinstance(op, ast.Eq):
                    if not (left == right):
                        return False
                elif isinstance(op, ast.NotEq):
                    if not (left != right):
                        return False
                elif isinstance(op, ast.Lt):
                    if not (left < right):
                        return False
                elif isinstance(op, ast.Gt):
                    if not (left > right):
                        return False
                elif isinstance(op, ast.LtE):
                    if not (left <= right):
                        return False
                elif isinstance(op, ast.GtE):
                    if not (left >= right):
                        return False
                else:
                    raise EvalError("Unsupported comparison")
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                for v in node.values:
                    if not bool(self._eval_ast_safe(v)):
                        return False
                return True
            if isinstance(node.op, ast.Or):
                for v in node.values:
                    if bool(self._eval_ast_safe(v)):
                        return True
                return False
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == 'si':
                attr = node.attr
                if attr == 'true':
                    return True
                elif attr == 'false':
                    return False
                elif attr == 'null':
                    return None
                else:
                    raise EvalError(f"Unknown si attribute: {attr}")
            else:
                value = self._eval_ast_safe(node.value)
                return getattr(value, node.attr)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):
                value_node = node.func.value
                if isinstance(value_node, ast.Name) and value_node.id == 'si':
                    attr = node.func.attr
                    if attr == 'num':
                        if len(node.args) != 1:
                            raise EvalError("si.num ожидает 1 аргумент")
                        arg = self._eval_ast_safe(node.args[0])
                        return self._to_number(arg)
                    elif attr == 'input':
                        if len(node.args) > 1:
                            raise EvalError("si.input expects at most 1 argument")
                        prompt = ""
                        if node.args:
                            arg = self._eval_ast_safe(node.args[0])
                            prompt = str(arg)
                        prompt = prompt + " " if prompt else ""
                        if self.input_idx < len(self.input_list):
                            val = self.input_list[self.input_idx]
                            self.input_idx += 1
                            self.output += prompt + str(val) + "\n"
                            return val
                        else:
                            raise InputRequest(prompt or "Введите:")
                    else:
                        raise EvalError(f"Unsupported si function: {attr}")
                else:
                    value = self._eval_ast_safe(node.func.value)
                    meth = getattr(value, node.func.attr)
                    args = [self._eval_ast_safe(arg) for arg in node.args]
                    if node.keywords:
                        raise EvalError("Keyword arguments not supported")
                    return meth(*args)
            else:
                raise EvalError("Unsupported call type")
        raise EvalError(f"Unsupported expression element: {type(node).__name__}")
    def _to_number(self, v):
        if isinstance(v, (int, float)):
            return v
        try:
            s = str(v).strip()
            if s == "":
                return 0
            if s.isdigit() or (s.startswith('-') and s[1:].isdigit()):
                return int(s)
            return float(s)
        except:
            raise EvalError("Невозможно преобразовать в число")
@app.route("/")
def index():
    return render_template("index.html")
@app.route("/run", methods=["POST"])
def run_code():
    data = request.get_json(force=True) or {}
    code = data.get("code", "")
    inputs = data.get("inputs", [])
    interp = SibirInterpreter()
    try:
        result = interp.run(code, inputs)
        return jsonify({"output": result})
    except InputRequest as e:
        return jsonify({"needs_input": True, "prompt": e.prompt})
    except Exception as e:
        return jsonify({"error": str(e)})
if __name__ == "__main__":
    app.run(debug=True)