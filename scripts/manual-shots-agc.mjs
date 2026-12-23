export const AGC_SHOTS = [
  ["w-screen","/inspection"],["w-dashboard","/"],["w-parts","/parts"],["w-results","/results"],
  ["e-setup","/engineering/setup"],["e-parts","/engineering/parts"],["e-models","/engineering/models"],["e-models-import","/engineering/models?tab=import"],["e-detection","/engineering/detection"],["e-acquisition","/engineering/acquisition"],["e-calib","/engineering/calibration"],["e-io","/io"],["e-system","/system"],
  ...["pc","cameras","image","agc","dio","display","metrics","storage","share","mysql","updates","sam","assistant","agents","lock"].map((t)=>[`e-settings-${t}`,`/settings?tab=${t}`]),
].map(([name,url])=>({name,url,settle:3500}));
