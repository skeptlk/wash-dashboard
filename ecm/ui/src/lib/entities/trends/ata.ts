export type AtaCode = { code: string; description: string; group_name: string };

// Keep the detailed S7 categories in the catalog. Only these six get their own filter.
const categories = [
  {
    source: "Промывки",
    name: "Engine Wash",
    color: "text-blue-700 dark:text-blue-400",
  },
  {
    source: "Вентилятор",
    name: "Fan",
    color: "text-amber-700 dark:text-amber-400",
  },
  { source: "ВСУ", name: "APU", color: "text-violet-700 dark:text-violet-400" },
  {
    source: "Запросы ECM",
    name: "Group Requests",
    color: "text-emerald-700 dark:text-emerald-400",
  },
  {
    source: "VBV и VSV",
    name: "VBV and VSV",
    color: "text-cyan-700 dark:text-cyan-400",
  },
  {
    source: "EGT и ITT",
    name: "EGT and ITT",
    color: "text-rose-700 dark:text-rose-400",
  },
];
const other = { name: "Other", color: "text-slate-600 dark:text-slate-400" };

export function ataGroup(details?: AtaCode) {
  return (
    categories.find((group) => group.source === details?.group_name) ?? other
  );
}

function formatCodes(codes: string[]) {
  const ranges: string[] = [];
  for (let i = 0; i < codes.length; i++) {
    const start = i;
    while (Number(codes[i + 1]) === Number(codes[i]) + 1) i++;
    if (i - start >= 2) ranges.push(codes[start] + "–" + codes[i]);
    else ranges.push(...codes.slice(start, i + 1));
  }
  return ranges.join(", ");
}

export function ataOptions(codes: AtaCode[]) {
  return [...categories, other].map((group) => {
    const members = codes.filter((entry) => ataGroup(entry) === group);
    return {
      name: group.name,
      color: group.color,
      subtitle:
        group === other
          ? ""
          : formatCodes(members.map((entry) => entry.code).sort()),
    };
  });
}
