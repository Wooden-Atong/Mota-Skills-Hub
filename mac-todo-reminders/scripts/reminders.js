function run(argv) {
  const app = Application('Reminders');

  function errorText(e) {
    return String(e && e.message ? e.message : e);
  }

  function iso(d) {
    return d ? d.toISOString() : null;
  }

  function accountOf(list) {
    return list.container().name();
  }

  function listInfo(list) {
    return { name: list.name(), account: accountOf(list), id: list.id() };
  }

  function allLists() {
    return app.lists().map(listInfo);
  }

  function formatLists(lists) {
    return lists.map(function (l) { return l.name + '(' + l.account + ')'; }).join('、');
  }

  function findList(spec) {
    if (!spec || !spec.name) {
      return app.defaultList();
    }
    var lists = app.lists();
    var matches = lists.filter(function (l) { return l.name() === spec.name; });
    if (spec.account) {
      matches = matches.filter(function (l) { return accountOf(l) === spec.account; });
    }
    if (matches.length === 0) {
      throw new Error('未找到清单 "' + spec.name + '"。可用清单: ' + formatLists(allLists()));
    }
    if (matches.length > 1) {
      // 存在同名清单时优先用默认清单所在账户（当前是 iCloud），避免误写进本地清单。
      var defaultAccount = accountOf(app.defaultList());
      var preferred = matches.filter(function (l) { return accountOf(l) === defaultAccount; });
      if (preferred.length === 1) {
        return preferred[0];
      }
      throw new Error('存在多个同名清单 "' + spec.name + '"（' + formatLists(matches.map(listInfo)) + '），请通过 account 指定');
    }
    return matches[0];
  }

  try {
    var payload = JSON.parse(argv[0]);
    if (payload.op === 'lists') {
      return JSON.stringify({ ok: true, default: listInfo(app.defaultList()), lists: allLists() });
    }
    if (payload.op !== 'add') {
      return JSON.stringify({ ok: false, error: '未知操作: ' + payload.op });
    }

    var items = payload.items || [];
    var results = [];
    items.forEach(function (item, index) {
      var res = { ok: true, index: index, title: item.title };
      try {
        var list = findList({ name: item.list, account: item.account });
        var props = { name: item.title };
        if (item.notes) {
          props.body = item.notes;
        }
        if (item.dueEpoch !== null && item.dueEpoch !== undefined) {
          if (item.allDay) {
            props.alldayDueDate = new Date(item.dueEpoch);
          } else {
            props.dueDate = new Date(item.dueEpoch);
          }
        }
        if (item.remindEpoch !== null && item.remindEpoch !== undefined) {
          props.remindMeDate = new Date(item.remindEpoch);
        }
        if (typeof item.priority === 'number') {
          props.priority = item.priority;
        }

        var reminder = app.Reminder(props);
        list.reminders.push(reminder);
        var id = reminder.id();

        // 回读校验，避免提醒事项静默丢弃字段时仍报告成功。
        var found = list.reminders.whose({ id: id });
        if (!found || found.length === 0) {
          throw new Error('写入后回读未找到该提醒');
        }
        var r = found[0];
        res.id = id;
        res.title = r.name();
        res.list = list.name();
        res.account = accountOf(list);
        res.notes = r.body() || null;
        res.priority = r.priority();
        res.completed = r.completed();
        res.raw = {
          dueDate: iso(r.dueDate()),
          alldayDueDate: iso(r.alldayDueDate()),
          remindMeDate: iso(r.remindMeDate())
        };
      } catch (e) {
        res.ok = false;
        res.error = errorText(e);
      }
      results.push(res);
    });

    return JSON.stringify({ ok: results.every(function (r) { return r.ok; }), results: results });
  } catch (e) {
    return JSON.stringify({ ok: false, error: errorText(e) });
  }
}
