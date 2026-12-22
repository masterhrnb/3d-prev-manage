// Macに最初から入っている画像認識(Vision)に、見本画像に何が写っているかを聞く。
// 画像も答えも、このMacの外には出ない。 osascript -l JavaScript look.js 画像
ObjC.import('Foundation');
ObjC.import('Vision');

function run(argv) {
  const ask = cpu => {
    const request = $.VNClassifyImageRequest.alloc.init;
    if (cpu) request.usesCPUOnly = true;
    const handler = $.VNImageRequestHandler.alloc.initWithURLOptions($.NSURL.fileURLWithPath(argv[0]), $.NSDictionary.dictionary);
    const problem = Ref();
    if (!handler.performRequestsError($.NSArray.arrayWithObject(request), problem)) return ObjC.unwrap(problem[0].localizedDescription);
    const out = [], list = request.results;
    for (let i = 0; i < list.count; i++) {
      const o = list.objectAtIndex(i), sure = Number(o.confidence);
      if (sure >= 0.15) out.push([ObjC.unwrap(o.identifier), Math.round(sure * 100) / 100]);
    }
    return out.sort((a, b) => b[1] - a[1]).slice(0, 10);
  };
  let got = ask(false);
  if (typeof got === 'string') got = ask(true); // 画像処理の部品が使えないMacでは、普通の計算でもう一度
  return JSON.stringify(got);
}
