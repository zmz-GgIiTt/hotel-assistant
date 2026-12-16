const sample = {
  "examples": [
    {
      "message": "早餐几点开始？推荐附近景点，走过去多久，再送两瓶水",
      "tasks": [
        {
          "kind": "hotel",
          "text": "早餐供应时间为 07:00 至 10:00，地点为一层全日制餐厅。",
          "sources": [
            "早餐时间和餐厅"
          ]
        },
        {
          "kind": "places",
          "names": [
            "五四广场",
            "青岛奥帆中心",
            "八大关"
          ]
        },
        {
          "kind": "route",
          "after": 1,
          "mode": "walking"
        },
        {
          "kind": "room",
          "items": {
            "water": 2
          }
        }
      ]
    },
    {
      "message": "早餐在哪里，几点结束？",
      "tasks": [
        {
          "kind": "hotel",
          "text": "早餐供应时间为 07:00 至 10:00，地点为一层全日制餐厅。",
          "sources": [
            "早餐时间和餐厅"
          ]
        }
      ]
    },
    {
      "message": "推荐附近景点，打车要多久",
      "tasks": [
        {
          "kind": "places",
          "names": [
            "五四广场",
            "青岛奥帆中心",
            "八大关"
          ]
        },
        {
          "kind": "route",
          "after": 0,
          "mode": "driving"
        }
      ]
    },
    {
      "message": "送两条毛巾和一双拖鞋",
      "tasks": [
        {
          "kind": "room",
          "items": {
            "towels": 2,
            "slippers": 1
          }
        }
      ]
    },
    {
      "message": "我想寄存行李",
      "tasks": [
        {
          "kind": "hotel",
          "text": "可以到一层前台办理行李寄存。",
          "sources": [
            "行李寄存"
          ]
        }
      ]
    },
    {
      "message": "退房时间是几点",
      "tasks": [
        {
          "kind": "hotel",
          "text": "常规退房时间为中午 12:00。延迟退房请联系前台确认。",
          "sources": [
            "退房时间"
          ]
        }
      ]
    },
    {
      "message": "WiFi 怎么连",
      "tasks": [
        {
          "kind": "hotel",
          "text": "住客可选择客房内指引上的网络名称，按页面提示连接。",
          "sources": [
            "住客 Wi-Fi"
          ]
        }
      ]
    }
  ],
  "catalog": {
    "towels": "补送毛巾",
    "water": "补送饮用水",
    "cleaning": "客房清洁",
    "slippers": "补送拖鞋"
  },
  "stages": [
    "待分配",
    "已分配",
    "处理中",
    "已完成"
  ],
  "articles": [
    [
      "早餐时间和餐厅",
      "早餐 早饭 自助早餐 餐厅",
      "早餐供应时间为 07:00 至 10:00，地点为一层全日制餐厅。",
      "public"
    ],
    [
      "退房时间",
      "退房 离店 最晚退房",
      "常规退房时间为中午 12:00。延迟退房请联系前台确认。",
      "public"
    ],
    [
      "行李寄存",
      "行李 寄存 行李寄放",
      "可以到一层前台办理行李寄存。",
      "public"
    ],
    [
      "住客 Wi-Fi",
      "无线网络 wifi wi-fi 上网",
      "住客可选择客房内指引上的网络名称，按页面提示连接。",
      "guest"
    ]
  ]
};
