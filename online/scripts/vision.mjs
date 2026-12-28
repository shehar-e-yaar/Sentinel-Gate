import {copyFile,mkdir} from 'node:fs/promises';
const pkg="node_modules/@vladmandic/face-api/";
const out="public/vision/";
await mkdir(out,{recursive:true});
for(const file of ["dist/face-api.js","LICENSE",...["face_landmark_68_tiny_model","face_recognition_model","tiny_face_detector_model"].flatMap(name=>["model/"+name+".bin","model/"+name+"-weights_manifest.json"])]){
 await copyFile(pkg+file,out+file.split("/").pop());
}
