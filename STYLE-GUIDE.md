# Team 3 style guide

This guide applies to maintained code, templates, configuration, and documentation. It extends Project 1 with language-specific practices for the web application. This Markdown file is the source of truth; the root `Style Guide.pdf` contains the same rules. The PDF in `src/team-3-project-1/` is the historical Project 1 guide.

Generated Javadoc, third-party packages and skills, binaries, images, and imported datasets retain their original format. Edit their source or generator rather than formatting generated or vendor files.

## 1. Shared formatting

- Use UTF-8, LF line endings, spaces for indentation, and a final newline. Remove trailing whitespace.
- Put spaces around binary operators and after commas. Keep indexing and member access tight: `items[index]`, `row.name`.
- Do not separate a function name from its opening parenthesis. Put a space after control keywords such as `if`, `for`, and `while`.
- Separate file headers from code and separate functions and logical groups with blank lines. Avoid repeated blank lines for decoration.
- Prefer lines of about 100 characters or fewer; Python uses an 88-character formatting target. URLs, SQL/string literals, tables, and readable template expressions may exceed these targets.
- Wrap calls and declarations at argument boundaries, with continuation indentation consistent with the language.

## 2. Indentation and control flow

| Language       | Spaces per block |
| -------------- | ---------------: |
| Python         |                4 |
| C++            |                4 |
| Java           |                2 |
| JavaScript     |                2 |
| HTML and Jinja |                2 |
| CSS            |                2 |
| SQL            |                4 |

- Indent function, loop, conditional, class, template, and switch-case bodies.
- Put opening braces on the declaration line and `else`, `catch`, and `finally` alongside the preceding closing brace in brace-based languages.
- Expand multi-step branches onto separate lines. Existing Java/C++ single-statement guards may omit braces when indentation makes the body clear. Use braces for new or edited multi-step branches.
- Python always uses indented blocks; do not combine Python statements with semicolons.
- Declare variables near first use. Prefer one declaration per line; closely related values of the same type may share a declaration.

## 3. Naming

| Element                                                    | Convention                                        | Example                              |
| ---------------------------------------------------------- | ------------------------------------------------- | ------------------------------------ |
| Python modules, variables, parameters, functions, fixtures | `snake_case`                                      | `read_menu`, `customer_id`           |
| Java, JavaScript, C++ variables and functions/methods      | `camelCase`                                       | `orderLines`, `showCategory`         |
| Classes and named types                                    | `PascalCase`                                      | `CashierGUI`, `OrderError`           |
| Shared fixed constants                                     | `UPPER_SNAKE_CASE`                                | `TAX_RATE`                           |
| CSS classes, custom properties, HTML IDs                   | `kebab-case`                                      | `menu-grid`, `--red-dark`            |
| New SQL tables and columns                                 | `snake_case`                                      | `customer_web_order`                 |
| Documentation filenames                                    | Descriptive names consistent with their directory | `SOURCE-FILES.md`, `sprint-goals.md` |

- Java filenames match their public class. Python and C++ filenames use lowercase words separated by underscores; headers use `.h`.
- JavaScript `const` bindings for objects, DOM nodes, or functions use `camelCase`; reserve uppercase names for shared fixed values.
- Use descriptive names. Short local names are acceptable in small scopes, such as loop indexes, handlers, and JDBC resources. Familiar abbreviations include `conn`, `db`, `dao`, `qty`, and `id`.
- Preserve names defined by libraries, overrides, protocols, environment variables, existing schemas, JSON payloads, form fields, and external assets. Follow the owning API rather than renaming its identifiers for appearance.
- Python special methods, private prefixes, fixtures, and tests follow Python conventions.

## 4. Python

- Follow PEP 8 naming, import grouping, and whitespace conventions, and PEP 257 docstrings.
- Use a module docstring as the file-purpose header. Document named functions, methods, and classes with triple-double-quoted docstrings as the first statement in the body.
- Leave two blank lines between top-level definitions and one between methods or nested definitions where appropriate.
- Group imports as standard library, third-party, then project imports, separated by blank lines. Prefer explicit imports; retain conventional library aliases such as `EC`.
- Use consistent double-quoted strings unless another form improves escaping or is required by embedded content. Use parentheses for continuation and trailing commas in multiline collections and calls.
- Catch specific expected exceptions; do not use a bare `except` in maintained application code.
- Keep framework entry points and endpoint names stable. Add type annotations when they clarify interfaces; they are not required for every existing Flask view or test helper.

## 5. Java and C++

- Retain two-space Java and four-space C++ block indentation.
- Document file purpose and named functions/methods with preceding comments. Use Javadoc for Java public interfaces and explain parameters or return values when useful.
- Use `camelCase` methods and variables, `PascalCase` types, and uppercase constants. Preserve overrides and external API names.
- Use C++ `auto` when the type is clear or spelling it out obscures the code. Use templates when one implementation naturally serves multiple types; do not introduce abstraction solely for style.
- Preserve JDBC cleanup, transactions, and data-generation behavior during formatting.

## 6. JavaScript

- Use two-space blocks, semicolons, and strict equality. Prefer `const`; use `let` for reassignment.
- Use `camelCase` function and variable names and consistent quotes within each file. Quotes in template literals or embedded syntax may differ.
- Separate named helpers with blank lines and document their purpose before the definition.
- Small inline callbacks may rely on a descriptive surrounding call, variable name, or section comment. Comment non-obvious constraints and side effects instead of repeating obvious operations.
- Use `async`/`await` consistently with nearby code and handle request failures where the interface can show useful feedback.
- Preserve JSON field names and browser storage keys shared with the server or existing clients.

## 7. HTML, Jinja, and CSS

- Use lowercase HTML tags and attribute names, double-quoted attribute values, and two-space nesting. Wrap long attribute lists consistently.
- Indent Jinja control blocks with their contents. Preserve expression values, URLs, and form names.
- Begin templates with a Jinja purpose comment and document reusable macros. Obvious expressions and inline blocks do not require individual comments.
- Use semantic elements, control labels, and image text alternatives. Preserve accessibility attributes during formatting.
- Put CSS opening braces on the selector line, each declaration on its own line, and closing braces on their own line. Put a space after declaration colons and end declarations with semicolons.
- Separate CSS rule blocks with blank lines. Use short section comments where helpful. Preserve selector order and values to retain the cascade.

## 8. SQL and configuration

- Use uppercase SQL keywords, spaces around operators, and four-space indentation for multiline statements. Separate logical statements with blank lines.
- Start standalone SQL files with a purpose comment. Explain migrations and important data assumptions near the relevant statement.
- Preserve existing table/column spellings and quoted identifiers. New identifiers use `snake_case`; do not rename a deployed schema in a style pass.
- Parameterize application query values. Formatting must preserve SQL strings, placeholders, transactions, and migration semantics.
- Keep configuration syntax valid, using its conventional indentation. Preserve required filenames, keys, and external values. Document environment settings in `.env.example` without adding real credentials.

## 9. Markdown and project documents

- Use one level-one title followed by descriptive headings in order. Separate headings, paragraphs, lists, tables, blockquotes, and fenced code blocks with blank lines.
- Use `-` for unordered lists, `1.` for ordered lists, and `[ ]` / `[x]` for tasks. Indent continued list content consistently.
- Label fenced code blocks with a language when known. Keep commands and configuration examples executable during formatting.
- Use backticks for identifiers, paths, and short commands. Use descriptive links and relative links for repository files; retain exact URLs when the URL itself is the information being documented.
- Use valid Markdown tables for comparisons. Long URLs and table rows may exceed the prose line target.
- Remove empty list placeholders and unmatched emphasis markers. Use paragraph breaks or explicit HTML breaks instead of trailing spaces. Preserve historical facts, quotes, code examples, and recorded test results.
- Link the root README to this guide and the source-file purpose index. Disclose AI assistance accurately in `AI-USE.md`.

## 10. Review and maintenance

The team enforces this guide through author review and peer review. Review code and documents against the applicable language rules, check whitespace, and run relevant syntax checks and tests before merging. Formatters may assist with cleanup or editing.

Update the Markdown guide and root PDF together when rules change. Update affected documents and AI disclosures with the implementation. Keep compatibility names stable and verify that formatting preserves executable behavior.

## References

These sources inform the language-specific conventions. Repository choices, including indentation widths and line-length targets, take precedence.

- [PEP 8: Python style conventions](https://peps.python.org/pep-0008/)
- [PEP 257: Python docstring conventions](https://peps.python.org/pep-0257/)
- [MDN JavaScript code conventions](https://developer.mozilla.org/en-US/docs/MDN/Writing_guidelines/Code_style_guide/JavaScript)
