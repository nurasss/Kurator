const samples = [
  {
    "slug": "github-dev",
    "operations": 28,
    "rawTokens": 6389,
    "tokens": 1500,
    "tools": [
      {
        "name": "get_repository_context",
        "description": "Get repository metadata and activity counters and retrieve linked details (List repository topics).",
        "steps": [
          "GET /repos/{owner}/{repo}",
          "GET /repos/{owner}/{repo}/topics"
        ],
        "readonly": true,
        "yaml": "name: get_repository_context\ndescription: Get repository metadata and activity counters and retrieve linked details\n  (List repository topics).\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\nsteps:\n- call: getRepository\n  map:\n    owner: $.owner\n    repo: $.repo\n  save_as: repository\n- call: getReposOwnerRepoTopics\n  map:\n    owner: $.owner\n    repo: $.repo\n  save_as: details\noutput:\n  pick:\n  - id\n  - full_name\n  - description\n  - default_branch\n  - visibility\n  - stargazers_count\nreadonly: true\n"
      },
      {
        "name": "get_issue_context",
        "description": "Get single issue details by issue number and retrieve linked details (List comments posted on an issue).",
        "steps": [
          "GET /repos/{owner}/{repo}/issues/{issue_number}",
          "GET /repos/{owner}/{repo}/issues/{issue_number}/comments"
        ],
        "readonly": true,
        "yaml": "name: get_issue_context\ndescription: Get single issue details by issue number and retrieve linked details\n  (List comments posted on an issue).\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\n  issue_number:\n    type: integer\n    required: true\n    description: path parameter issue_number\nsteps:\n- call: getIssue\n  map:\n    owner: $.owner\n    repo: $.repo\n    issue_number: $.issue_number\n  save_as: issue\n- call: listIssueComments\n  map:\n    owner: $.owner\n    repo: $.repo\n    issue_number: $.issue_number\n  save_as: details\noutput:\n  pick:\n  - id\n  - number\n  - title\n  - state\n  - assignee\n  - labels\nreadonly: true\n"
      },
      {
        "name": "create_issue",
        "description": "Create a new issue in a repository",
        "steps": [
          "POST /repos/{owner}/{repo}/issues"
        ],
        "readonly": false,
        "yaml": "name: create_issue\ndescription: Create a new issue in a repository\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\n  title:\n    required: true\n    description: Issue title\n  body:\n    description: Markdown issue description\n  labels:\n    type: array\n    description: Field labels\n    items:\n      type: string\n  assignee:\n    description: Field assignee\nsteps:\n- call: createIssue\n  map:\n    owner: $.owner\n    repo: $.repo\n    title: $.title\n    body: $.body\n    labels: $.labels\n    assignee: $.assignee\nreadonly: false\n"
      },
      {
        "name": "list_user_repos",
        "description": "List repositories accessible to the authenticated developer",
        "steps": [
          "GET /user/repos"
        ],
        "readonly": true,
        "yaml": "name: list_user_repos\ndescription: List repositories accessible to the authenticated developer\ninputs:\n  visibility:\n    description: Filter repository visibility\n    enum:\n    - all\n    - public\n    - private\n  sort:\n    description: Sort order\n    enum:\n    - created\n    - updated\n    - pushed\n    - full_name\nsteps:\n- call: listUserRepos\n  map:\n    visibility: $.visibility\n    sort: $.sort\noutput:\n  pick:\n  - id\n  - full_name\n  - description\n  - default_branch\n  - visibility\nreadonly: true\n"
      },
      {
        "name": "list_repo_issues",
        "description": "Search and list repository issues by state, label, or assignee",
        "steps": [
          "GET /repos/{owner}/{repo}/issues"
        ],
        "readonly": true,
        "yaml": "name: list_repo_issues\ndescription: Search and list repository issues by state, label, or assignee\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\n  state:\n    description: Issue state filter\n    enum:\n    - open\n    - closed\n    - all\n    default: open\n  labels:\n    description: Comma-separated label names\n  assignee:\n    description: Filter by assignee login\nsteps:\n- call: listRepoIssues\n  map:\n    owner: $.owner\n    repo: $.repo\n    state: $.state\n    labels: $.labels\n    assignee: $.assignee\noutput:\n  pick:\n  - id\n  - number\n  - title\n  - state\n  - assignee\nreadonly: true\n"
      },
      {
        "name": "list_pull_requests",
        "description": "List pull requests in repository filtered by state or target branch",
        "steps": [
          "GET /repos/{owner}/{repo}/pulls"
        ],
        "readonly": true,
        "yaml": "name: list_pull_requests\ndescription: List pull requests in repository filtered by state or target branch\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\n  state:\n    description: query parameter state\n    enum:\n    - open\n    - closed\n    - all\n    default: open\n  base:\n    description: Filter by target base branch\nsteps:\n- call: listPullRequests\n  map:\n    owner: $.owner\n    repo: $.repo\n    state: $.state\n    base: $.base\noutput:\n  pick:\n  - id\n  - number\n  - title\n  - state\n  - head_branch\nreadonly: true\n"
      },
      {
        "name": "list_releases",
        "description": "List published releases and tags",
        "steps": [
          "GET /repos/{owner}/{repo}/releases"
        ],
        "readonly": true,
        "yaml": "name: list_releases\ndescription: List published releases and tags\ninputs:\n  owner:\n    required: true\n    description: path parameter owner\n  repo:\n    required: true\n    description: path parameter repo\nsteps:\n- call: listReleases\n  map:\n    owner: $.owner\n    repo: $.repo\noutput:\n  pick:\n  - id\n  - tag_name\n  - name\n  - draft\n  - prerelease\nreadonly: true\n"
      }
    ]
  },
  {
    "slug": "kaspi-merchant-kz",
    "operations": 24,
    "rawTokens": 4133,
    "tokens": 1303,
    "tools": [
      {
        "name": "get_order_context",
        "description": "Получить карточку заказа по идентификатору и связанные данные (Получить накладную доставки, трек-код и адрес ПВЗ по заказу).",
        "steps": [
          "GET /orders/{order_id}",
          "GET /orders/{order_id}/waybill"
        ],
        "readonly": true,
        "yaml": "name: get_order_context\ndescription: Получить карточку заказа по идентификатору и связанные данные (Получить\n  накладную доставки, трек-код и адрес ПВЗ по заказу).\ninputs:\n  order_id:\n    required: true\n    description: ID заказа (например ORD-KZ-90412)\nsteps:\n- call: getMerchantOrder\n  map:\n    order_id: $.order_id\n  save_as: order\n- call: getOrderWaybill\n  map:\n    order_id: $.order_id\n  save_as: details\noutput:\n  pick:\n  - id\n  - code\n  - status\n  - totalPrice\n  - city\n  - currency\nreadonly: true\n"
      },
      {
        "name": "get_inventory_context",
        "description": "Получить цену и остатки по конкретному SKU и связанные данные (История изменения цены SKU за 30 дней).",
        "steps": [
          "GET /offers/{sku}",
          "GET /offers/{sku}/history"
        ],
        "readonly": true,
        "yaml": "name: get_inventory_context\ndescription: Получить цену и остатки по конкретному SKU и связанные данные (История\n  изменения цены SKU за 30 дней).\ninputs:\n  sku:\n    required: true\n    description: path parameter sku\nsteps:\n- call: getOfferDetails\n  map:\n    sku: $.sku\n  save_as: inventory\n- call: getOfferPriceHistory\n  map:\n    sku: $.sku\n  save_as: details\noutput:\n  pick:\n  - sku\n  - title\n  - priceKzt\n  - availableQty\n  - warehouseId\nreadonly: true\n"
      },
      {
        "name": "accept_merchant_order",
        "description": "Принять заказ в сборку и сформировать накладную",
        "steps": [
          "POST /orders/{order_id}/accept"
        ],
        "readonly": false,
        "yaml": "name: accept_merchant_order\ndescription: Принять заказ в сборку и сформировать накладную\ninputs:\n  order_id:\n    required: true\n    description: path parameter order_id\n  warehouse_id:\n    description: Field warehouse_id\n  comment:\n    description: Field comment\nsteps:\n- call: acceptMerchantOrder\n  map:\n    order_id: $.order_id\n    warehouse_id: $.warehouse_id\n    comment: $.comment\nreadonly: false\n"
      },
      {
        "name": "find_merchant_orders",
        "description": "Найти заказы магазина по статусу, городу или дате",
        "steps": [
          "GET /orders"
        ],
        "readonly": true,
        "yaml": "name: find_merchant_orders\ndescription: Найти заказы магазина по статусу, городу или дате\ninputs:\n  status:\n    description: Статус заказа\n    enum:\n    - APPROVED_BY_BANK\n    - ACCEPTED_BY_MERCHANT\n    - PICKUP\n    - DELIVERY\n    - COMPLETED\n    - CANCELLED\n  city:\n    description: Город доставки (Almaty, Astana, Shymkent)\n  delivery_mode:\n    description: query parameter delivery_mode\n    enum:\n    - DELIVERY_LOCAL\n    - DELIVERY_PICKUP\n    - DELIVERY_REGIONAL\nsteps:\n- call: findMerchantOrders\n  map:\n    status: $.status\n    city: $.city\n    delivery_mode: $.delivery_mode\noutput:\n  pick:\n  - id\n  - code\n  - status\n  - city\n  - totalPrice\nreadonly: true\n"
      },
      {
        "name": "list_pickup_points",
        "description": "Список активных пунктов приёма и выдачи заказов (ПВЗ) по городу",
        "steps": [
          "GET /pickup-points"
        ],
        "readonly": true,
        "yaml": "name: list_pickup_points\ndescription: Список активных пунктов приёма и выдачи заказов (ПВЗ) по городу\ninputs:\n  city:\n    description: query parameter city\nsteps:\n- call: listPickupPoints\n  map:\n    city: $.city\noutput:\n  pick:\n  - pointId\n  - address\n  - openHours\nreadonly: true\n"
      },
      {
        "name": "list_merchant_warehouses",
        "description": "Список складов мерчанта в городах Казахстана",
        "steps": [
          "GET /warehouses"
        ],
        "readonly": true,
        "yaml": "name: list_merchant_warehouses\ndescription: Список складов мерчанта в городах Казахстана\nsteps:\n- call: listMerchantWarehouses\noutput:\n  pick:\n  - warehouseId\n  - city\nreadonly: true\n"
      },
      {
        "name": "list_customer_returns",
        "description": "Список заявок покупателей на возврат и споры",
        "steps": [
          "GET /returns"
        ],
        "readonly": true,
        "yaml": "name: list_customer_returns\ndescription: Список заявок покупателей на возврат и споры\ninputs:\n  status:\n    description: query parameter status\n    enum:\n    - OPEN\n    - APPROVED\n    - REJECTED\n    - REFUNDED\nsteps:\n- call: listCustomerReturns\n  map:\n    status: $.status\noutput:\n  pick:\n  - returnId\n  - orderId\n  - reason\n  - status\n  - amountKzt\nreadonly: true\n"
      }
    ]
  }
];
