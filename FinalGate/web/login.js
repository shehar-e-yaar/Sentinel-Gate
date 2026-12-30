"use strict";
const $ = id => document.getElementById(id);
const form = $("login");
const submit = form.querySelector("button");
let setup = false;
function showError(message) {
  $("error").textContent=message;
  $("error").hidden=!message;
}
async function ready() {
  try {
    const response = await fetch("/status");
    if (!response.ok) throw Error();
    const status=await response.json();
    if(status.version!==3){
      if(location.port==="48731")location.replace("http://127.0.0.1:48733/");
      else showError("Please start the updated Sentinel launcher.");
      return;
    }
    setup = !status.configured;
    if (setup) {
      $("title").textContent="Set up admin";
      $("hint").textContent="Choose a password of at least 8 characters. You’ll also use it to issue and revoke visitor passes.";
      $("passwordText").textContent="New password";
      form.elements.password.autocomplete="new-password";
      form.elements.confirm.required=true;
      $("repeat").hidden=false;
      $("action").textContent="Create account and start";
    }
    submit.disabled=false;
  } catch { showError("The launcher is unavailable. Reopen Sentinel on this computer."); }
}
form.onsubmit=async e=>{
  e.preventDefault();
  showError("");
  const data=Object.fromEntries(new FormData(form));
  if(setup && data.confirm!==data.password){showError("The passwords do not match.");return;}
  const label=$("action").textContent;
  submit.disabled=true;
  $("action").textContent="Starting the gate console…";
  try{
    const res=await fetch("/signin",{method:"POST",headers:{"Content-Type":"application/json","X-Sentinel":"login"},body:JSON.stringify(data)});
    const result=await res.json();
    if(!res.ok || !result.key)throw Error(result.error||"Unable to sign in.");
    sessionStorage.setItem("gateKey",result.key);
    form.reset();
    location.replace("/console");
  }catch(err){
    showError(err.message);
    submit.disabled=false;
    $("action").textContent=label;
    form.elements.password.select();
  }
};
ready();
